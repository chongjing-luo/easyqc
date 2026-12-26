"""Windows that neither block nor sit above the main window.

Editing windows (新增列, 筛选, 重命名列, 从模板添加, 复制项目 …) used to be
modal and "transient" for the window that opened them: while one was open
the main window could not be used, and it always stayed in front of it.

``make_independent(window)`` turns such a window into an ordinary top-level
window: not modal, with its own title-bar buttons, and with no transient
parent, so the window manager lets the main window come in front of it. The
Qt parent is kept, so the window is still deleted with its owner and keeps
its owner's style. ``show_window(window)`` shows it (or brings it back) in
front.

Short questions stay modal on purpose: ``QMessageBox`` confirmations, file
and folder pickers and the "no rater yet" question at QC start are answered
and closed at once, and answering them later could act on changed data.
"""

from __future__ import annotations

from PySide6.QtCore import QCoreApplication, QEvent, QObject, QSettings, Qt
from PySide6.QtWidgets import QDialog, QWidget

from gui_qt.theme import size_window_to_screen

INDEPENDENT_PROPERTY = "easyqcIndependentWindow"

# All flags of such a window, set as a whole. Do not take single flags away
# with ``& ~flag``: on Windows, from Python 3.11 on, ``~`` of a window flag
# drops the high bits, WindowCloseButtonHint among them, and the close button
# is gray.
_WINDOW_FLAGS = (
    Qt.WindowType.Window
    | Qt.WindowType.WindowTitleHint
    | Qt.WindowType.WindowSystemMenuHint
    | Qt.WindowType.WindowMinMaxButtonsHint
    | Qt.WindowType.WindowCloseButtonHint
)


class _NoTransientParent(QObject):
    """Drop the transient parent Qt gives a parented window each time it shows.

    The Show event arrives before the native window is mapped, so the window
    manager never sees the window as belonging to (and kept above) its owner.
    """

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:  # noqa: N802
        if event.type() == QEvent.Type.Show and isinstance(watched, QWidget):
            handle = watched.windowHandle()
            if handle is not None and handle.transientParent() is not None:
                handle.setTransientParent(None)
        return False


_FILTER: _NoTransientParent | None = None


def _transient_filter() -> _NoTransientParent:
    global _FILTER
    if _FILTER is None:
        _FILTER = _NoTransientParent(QCoreApplication.instance())
    return _FILTER


def is_independent(window: QWidget) -> bool:
    return bool(window.property(INDEPENDENT_PROPERTY))


def make_independent(window: QWidget) -> QWidget:
    """Make ``window`` a non-modal ordinary window; call before it is shown."""

    if not isinstance(window, QWidget):
        raise TypeError("make_independent requires a QWidget")
    if window.isVisible():
        # Changing window flags hides a visible window; do it before showing.
        raise RuntimeError("make_independent must be called before the window is shown")
    if isinstance(window, QDialog):
        window.setModal(False)
    window.setWindowModality(Qt.WindowModality.NonModal)
    window.setWindowFlags(_WINDOW_FLAGS)
    window.installEventFilter(_transient_filter())
    window.setProperty(INDEPENDENT_PROPERTY, True)
    return window


# A remembered table window smaller than this was never sized by a person.
_SMALLEST_REMEMBERED = (480, 320)


def place_table_window(window: QWidget, owner: QWidget, settings_key: str) -> None:
    """Size and place a table window about to be shown.

    The size and place it was last closed with, or else most of the screen
    its owner is on, in the middle. The place is set explicitly: without a
    transient parent the window manager may put the window in a corner.
    """

    geometry = QSettings().value(settings_key)
    if geometry and window.restoreGeometry(geometry):
        normal = window.normalGeometry()
        least_width, least_height = _SMALLEST_REMEMBERED
        if normal.width() >= least_width and normal.height() >= least_height:
            return
    screen = owner.screen()
    if screen is not None:
        window.setScreen(screen)
    size_window_to_screen(window, width_ratio=0.85, height_ratio=0.85)
    if screen is not None:
        frame = window.rect()
        frame.moveCenter(screen.availableGeometry().center())
        window.move(frame.topLeft())


def show_window(window: QWidget) -> QWidget:
    """Show ``window`` without blocking anything, in front of other windows."""

    if not is_independent(window):
        make_independent(window)
    if window.isMinimized():
        window.showNormal()
    else:
        window.show()
    window.raise_()
    window.activateWindow()
    return window


__all__ = [
    "INDEPENDENT_PROPERTY",
    "is_independent",
    "make_independent",
    "place_table_window",
    "show_window",
]
