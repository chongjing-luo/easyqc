"""Hover help with an example for fields, buttons and list items (Patterns R2-1).

A field's own tooltip often shows the user's value (a module name, a path)
or simply repeats a button's text. ``install_field_help`` keeps that and adds
an explanation with an example from :data:`gui_qt.i18n.MESSAGES`, in the
interface language at the moment the tooltip opens::

    install_field_help(self.module_name, "help.module.name", language)

Hovering shows ``<value>`` (when there is one), a blank line, then the help.

Items of a drop-down list or a list view get their own help with
``install_item_help``: the help of the item under the mouse appears while the
list is open, *before* anything is chosen, and the closed drop-down shows the
help of its current item::

    install_item_help(self.function_combo, lambda row, language: ...)

Help texts are shown as wrapped rich text, so a long explanation becomes a
readable paragraph instead of one line across the screen.
"""

from __future__ import annotations

import html
from typing import Callable

from PySide6.QtCore import QEvent, QObject, QPoint
from PySide6.QtGui import QHelpEvent
from PySide6.QtWidgets import (
    QAbstractButton,
    QAbstractItemView,
    QComboBox,
    QTabWidget,
    QToolTip,
    QWidget,
)

from gui_qt.i18n import LanguageController, get_or_create_language_controller

FIELD_HELP_PROPERTY = "easyqcFieldHelp"
ITEM_HELP_PROPERTY = "easyqcItemHelp"
_FIELD_FILTER_PROPERTY = "easyqcFieldHelpFilter"
_ITEM_FILTER_PROPERTY = "easyqcItemHelpFilter"

# ``provider(row, language)`` returns the help of one item (plain text, or
# rich text starting with "<qt>"), or "" when the item has none.
ItemHelpProvider = Callable[[int, LanguageController], str]


# Long help wraps at this width (pixels) instead of Qt's narrow default.
HELP_WIDTH = 460


def wrap_help_html(body: str, plain_length: int) -> str:
    """Rich-text body as a tooltip; long text gets a readable fixed width."""

    if plain_length > 90:
        body = f'<table width="{HELP_WIDTH}"><tr><td>{body}</td></tr></table>'
    return f"<qt>{body}</qt>"


def help_html(text: str) -> str:
    """Plain help text as rich text that wraps; rich text is returned as is."""

    if not text or text.lstrip().startswith("<qt>"):
        return text
    escaped = html.escape(text, quote=False).replace("\n", "<br>")
    return wrap_help_html(escaped, len(text))


def _plain(text: str) -> str:
    """Rich help text without tags (for combining with a field's own text)."""

    if not text.lstrip().startswith("<qt>"):
        return text
    from PySide6.QtGui import QTextDocumentFragment

    return QTextDocumentFragment.fromHtml(text).toPlainText()


class _FieldHelpFilter(QObject):
    def __init__(self, widget: QWidget, language: LanguageController) -> None:
        super().__init__(widget)
        self._language = language

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:  # noqa: N802
        if event.type() == QEvent.Type.ToolTip and isinstance(event, QHelpEvent):
            text = field_help_text(watched, self._language)
            if text:
                QToolTip.showText(event.globalPos(), help_html(text), watched)
                return True
        return False


class _ItemHelpFilter(QObject):
    """Shows the help of the item under the mouse in a list's viewport."""

    def __init__(
        self,
        view: QAbstractItemView,
        language: LanguageController,
    ) -> None:
        super().__init__(view)
        self._view = view
        self._language = language

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:  # noqa: N802
        if event.type() != QEvent.Type.ToolTip or not isinstance(event, QHelpEvent):
            return False
        index = self._view.indexAt(event.pos())
        text = item_help_text(self._view, index.row(), self._language) if index.isValid() else ""
        if text:
            QToolTip.showText(event.globalPos(), help_html(text), self._view.viewport())
        else:
            QToolTip.hideText()
        return True


def _item_provider(widget: QObject) -> ItemHelpProvider | None:
    provider = widget.property(ITEM_HELP_PROPERTY)
    return provider if callable(provider) else None


def item_help_text(
    widget: QObject,
    row: int,
    language: LanguageController | None = None,
) -> str:
    """The help of item ``row`` of a drop-down or list view ("" if none)."""

    provider = _item_provider(widget)
    if provider is None or row < 0:
        return ""
    language = language or get_or_create_language_controller()
    return provider(row, language) or ""


def field_help_text(
    widget: QObject,
    language: LanguageController | None = None,
) -> str:
    """The text the widget's tooltip shows: its own tooltip, then the help.

    A drop-down with item help adds the help of its current item.
    """

    language = language or get_or_create_language_controller()
    key = widget.property(FIELD_HELP_PROPERTY)
    own = widget.toolTip().strip() if isinstance(widget, QWidget) else ""
    help_text = language.tr(str(key)) if key else ""
    if isinstance(widget, QAbstractButton) and own == widget.text().strip():
        own = ""  # a button tooltip that only repeats the button text
    parts: list[str] = []
    if own and own != help_text:
        parts.append(own)
    if help_text:
        parts.append(help_text)
    if isinstance(widget, QComboBox):
        current = item_help_text(widget, widget.currentIndex(), language)
        if current:
            parts.append(_plain(current) if parts else current)
    if not key and not parts:
        return own
    if len(parts) == 1:
        return parts[0]
    return "\n\n".join(_plain(part) for part in parts)


def install_field_help(
    widget: QWidget,
    key: str,
    language: LanguageController | None = None,
) -> None:
    """Show the help text ``key`` (with an example) when hovering ``widget``."""

    if not isinstance(widget, QWidget):
        raise TypeError("field help needs a widget")
    language = language or get_or_create_language_controller()
    language.tr(key)  # an unknown key fails here, not on hover
    _ensure_field_filter(widget, language)
    widget.setProperty(FIELD_HELP_PROPERTY, key)


def _ensure_field_filter(widget: QWidget, language: LanguageController) -> None:
    if widget.property(_FIELD_FILTER_PROPERTY) is None:
        field_filter = _FieldHelpFilter(widget, language)
        widget.installEventFilter(field_filter)
        widget.setProperty(_FIELD_FILTER_PROPERTY, field_filter)


def install_item_help(
    widget: QComboBox | QAbstractItemView,
    provider: ItemHelpProvider,
    language: LanguageController | None = None,
) -> None:
    """Explain each item of ``widget`` on hover, before it is chosen.

    For a drop-down the help appears over the items of the open list, and
    the closed drop-down shows the help of its current item (after its own
    field help, if any).
    """

    if not callable(provider):
        raise TypeError("item help needs a provider")
    language = language or get_or_create_language_controller()
    if isinstance(widget, QComboBox):
        view = widget.view()
        _ensure_field_filter(widget, language)
    elif isinstance(widget, QAbstractItemView):
        view = widget
    else:
        raise TypeError("item help needs a drop-down or an item view")
    widget.setProperty(ITEM_HELP_PROPERTY, provider)
    if view is not widget:
        view.setProperty(ITEM_HELP_PROPERTY, provider)
    if view.property(_ITEM_FILTER_PROPERTY) is None:
        item_filter = _ItemHelpFilter(view, language)
        view.viewport().installEventFilter(item_filter)
        view.setProperty(_ITEM_FILTER_PROPERTY, item_filter)


class _TabHelpFilter(QObject):
    """Shows the help of the tab under the mouse."""

    def __init__(self, tabs: QTabWidget, language: LanguageController) -> None:
        super().__init__(tabs)
        self._tabs = tabs
        self._language = language

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:  # noqa: N802
        if event.type() != QEvent.Type.ToolTip or not isinstance(event, QHelpEvent):
            return False
        index = self._tabs.tabBar().tabAt(event.pos())
        text = item_help_text(self._tabs, index, self._language)
        if text:
            QToolTip.showText(event.globalPos(), help_html(text), self._tabs.tabBar())
            return True
        return False


def install_tab_help(
    tabs: QTabWidget,
    keys: dict[QWidget, str],
    language: LanguageController | None = None,
) -> None:
    """Explain each tab of ``tabs`` (looked up by its page) on hover."""

    language = language or get_or_create_language_controller()
    for key in keys.values():
        language.tr(key)  # unknown keys fail now

    def provider(index: int, language: LanguageController) -> str:
        key = keys.get(tabs.widget(index)) if index >= 0 else None
        return language.tr(key) if key else ""

    tabs.setProperty(ITEM_HELP_PROPERTY, provider)
    if tabs.property(_ITEM_FILTER_PROPERTY) is None:
        tab_filter = _TabHelpFilter(tabs, language)
        tabs.tabBar().installEventFilter(tab_filter)
        tabs.setProperty(_ITEM_FILTER_PROPERTY, tab_filter)


def keyed_item_help(
    keys: dict[object, str],
    widget: QComboBox,
) -> ItemHelpProvider:
    """A provider that looks up a MESSAGES key by the item's data."""

    def provider(row: int, language: LanguageController) -> str:
        key = keys.get(widget.itemData(row))
        return language.tr(key) if key else ""

    for key in keys.values():
        get_or_create_language_controller().tr(key)  # unknown keys fail now
    return provider


def show_item_help_at(view: QAbstractItemView, row: int) -> str:
    """Show the tooltip a hover over item ``row`` would show (for tests)."""

    index = view.model().index(row, 0)
    rect = view.visualRect(index)
    position = rect.center() if rect.isValid() else QPoint(1, 1)
    event = QHelpEvent(
        QEvent.Type.ToolTip,
        position,
        view.viewport().mapToGlobal(position),
    )
    filter_object = view.property(_ITEM_FILTER_PROPERTY)
    if filter_object is None:
        return ""
    filter_object.eventFilter(view.viewport(), event)
    return item_help_text(view, row)


__all__ = [
    "FIELD_HELP_PROPERTY",
    "ITEM_HELP_PROPERTY",
    "field_help_text",
    "help_html",
    "wrap_help_html",
    "install_field_help",
    "install_item_help",
    "install_tab_help",
    "item_help_text",
    "keyed_item_help",
    "show_item_help_at",
]
