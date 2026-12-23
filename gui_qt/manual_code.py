"""Copying code out of the documentation window.

A code block carries a button in its top right corner. Short code inside the
text and in tables, such as a formula, has no room for one and is copied by a
click on it.
"""

from __future__ import annotations

from PySide6.QtCore import QEvent, QPoint, QPointF, QRectF, QSize, Qt, QTimer, Slot
from PySide6.QtGui import QColor, QGuiApplication, QPainter, QTextFormat
from PySide6.QtWidgets import QTextBrowser, QToolButton, QToolTip, QWidget

from gui_qt.icons import glyph_icon
from gui_qt.theme import PALETTE, tool_icon

# Space between the code and the edge of its background.
CODE_PADDING = 10
# The width kept free at the right of the first line, for the button.
BUTTON_SPACE = 32
_BUTTON_SIZE = QSize(26, 24)
# How long a button says that the code was copied.
_COPIED_MS = 1500
# Marks short code inside the text, see ``ManualBrowser._style_inline``.
INLINE_CODE = QTextFormat.Property.UserProperty + 1


def is_code(block) -> bool:
    """Whether a text block is a line of a code block."""

    if not block.isValid():
        return False
    shape = block.blockFormat()
    return shape.hasProperty(QTextFormat.Property.BlockCodeFence) or shape.hasProperty(
        QTextFormat.Property.BlockCodeLanguage
    )


class CodeBlock:
    """One code block of the page: its place in the document and its button."""

    def __init__(self, first: int, last: int, code: str, parent: QWidget) -> None:
        self.first = first  # position of the first line in the document
        self.last = last  # position of the last line
        self.code = code
        self.area = QRectF()  # in the document, with the space around the code
        self.button = CopyButton(code, parent)


class CopyButton(QToolButton):
    """Copies one code block and says so for a moment."""

    def __init__(self, code: str, parent: QWidget) -> None:
        super().__init__(parent)
        self.code = code
        self.setObjectName("manualCopyButton")
        self.setAutoRaise(True)
        self.setIconSize(QSize(16, 16))
        self.setFixedSize(_BUTTON_SIZE)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._texts = ("", "")
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(_COPIED_MS)
        self._timer.timeout.connect(self._show_state)
        self.clicked.connect(self.copy)
        self._show_state()

    def set_texts(self, copy: str, copied: str) -> None:
        self._texts = (copy, copied)
        self._show_state()

    @Slot()
    def copy(self) -> None:
        QGuiApplication.clipboard().setText(self.code)
        self._timer.start()
        self._show_state()

    @Slot()
    def _show_state(self) -> None:
        copied = self._timer.isActive()
        self.setIcon(
            glyph_icon("check", PALETTE["success"], size=16) if copied else tool_icon("copy")
        )
        text = self._texts[copied]
        self.setToolTip(text)
        self.setAccessibleName(text)


class CodeCopier:
    """Gives a browser its copy buttons and the click on short code."""

    def __init__(self, browser: QTextBrowser, margin: int) -> None:
        self.browser = browser
        self.blocks: list[CodeBlock] = []
        self._margin = margin  # of the page, at the right of the code
        self._texts = {"copy": "", "copied": "", "click": ""}
        self._over_code = False
        self._cursor = browser.viewport().cursor()

    def set_texts(self, copy: str, copied: str, click: str) -> None:
        self._texts = {"copy": copy, "copied": copied, "click": click}
        for item in self.blocks:
            item.button.set_texts(copy, copied)

    # ---------------------------------------------------------- code blocks
    def clear(self) -> None:
        """Forget the blocks: their positions belong to the page shown so far."""

        for item in self.blocks:
            item.button.hide()
            item.button.deleteLater()
        self.blocks = []

    def rebuild(self) -> None:
        """Find the code blocks of the page and give each a button."""

        self.clear()
        block = self.browser.document().begin()
        while block.isValid():
            if not is_code(block):
                block = block.next()
                continue
            first, lines = block.position(), []
            while is_code(block):
                last = block.position()
                lines.append(block.text())
                block = block.next()
            # Without a last newline: pasted into a terminal it would run the
            # command at once.
            item = CodeBlock(first, last, "\n".join(lines), self.browser.viewport())
            item.button.set_texts(self._texts["copy"], self._texts["copied"])
            self.blocks.append(item)
        self.place()

    def place(self) -> None:
        """Move the buttons to their blocks after scrolling or a new layout."""

        document = self.browser.document()
        layout = document.documentLayout()
        offset = self._offset()
        right = self.browser.lineWrapColumnOrWidth() - self._margin
        for item in self.blocks:
            block = document.findBlock(item.first)
            top = layout.blockBoundingRect(block)
            end = layout.blockBoundingRect(document.findBlock(item.last))
            # The rectangle starts at the edge of the page, the line where the
            # text does: further right in a list.
            left = top.left() + block.layout().lineAt(0).x() - CODE_PADDING
            item.area = QRectF(
                left,
                top.top() - CODE_PADDING,
                right - left,
                end.bottom() - top.top() + 2 * CODE_PADDING,
            )
            corner = item.area.topRight() - offset
            item.button.move(
                round(corner.x()) - item.button.width() - 5, round(corner.y()) + 5
            )
            item.button.show()

    def paint(self, painter: QPainter) -> None:
        """Draw the background of the code blocks, below the text."""

        offset = self._offset()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(PALETTE["surface_sunken"]))
        for item in self.blocks:
            painter.drawRoundedRect(item.area.translated(-offset), 6, 6)

    def _offset(self) -> QPointF:
        return QPointF(
            self.browser.horizontalScrollBar().value(),
            self.browser.verticalScrollBar().value(),
        )

    # ----------------------------------------------------------- short code
    def short_code(self, point: QPoint) -> str:
        """Return the short code shown at a point of the viewport, or nothing."""

        if self.browser.anchorAt(point):
            return ""
        document = self.browser.document()
        position = document.documentLayout().hitTest(
            QPointF(point) + self._offset(), Qt.HitTestAccuracy.ExactHit
        )
        if position < 0:
            return ""
        # A search result or bold text can split one piece of code.
        found, inside = "", False
        iterator = document.findBlock(position).begin()
        while not iterator.atEnd():
            fragment = iterator.fragment()
            if fragment.charFormat().boolProperty(INLINE_CODE):
                found += fragment.text()
                inside = inside or (
                    fragment.position() <= position <= fragment.position() + fragment.length()
                )
            elif inside:
                break
            else:
                found = ""
            iterator += 1
        return found if inside else ""

    def hover(self, point: QPoint) -> None:
        """Show a hand over code that a click would copy."""

        over = bool(self.short_code(point))
        if over == self._over_code:
            return
        self._over_code = over
        viewport = self.browser.viewport()
        if over:
            self._cursor = viewport.cursor()
            viewport.setCursor(Qt.CursorShape.PointingHandCursor)
        else:
            viewport.setCursor(self._cursor)

    def click(self, point: QPoint) -> bool:
        """Copy the short code at ``point``; false when there is none."""

        code = self.short_code(point)
        if not code:
            return False
        QGuiApplication.clipboard().setText(code)
        self._tell(point, self._texts["copied"])
        return True

    def explain(self, event: QEvent) -> bool:
        """Answer a request for a tool tip over short code."""

        if not self.short_code(event.pos()):
            return False
        self._tell(event.pos(), self._texts["click"])
        return True

    def _tell(self, point: QPoint, text: str) -> None:
        viewport = self.browser.viewport()
        QToolTip.showText(viewport.mapToGlobal(point), text, viewport)


__all__ = [
    "BUTTON_SPACE", "CODE_PADDING", "INLINE_CODE", "CodeBlock", "CodeCopier",
    "CopyButton", "is_code",
]
