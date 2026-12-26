"""What EasyQC writes down is English, whatever language the interface shows.

Logs, the work journal and every value EasyQC fills in itself are read by
people who use the interface in either language, so they are written in one.

Errors are raised in Chinese (the source language of the interface) and get
into the logs with their text. Their English is part of the interface
(``gui_qt.i18n``), which ``core`` and ``utils`` must not import: the interface
hands its translation over with :func:`set_english_translation`. Without an
interface a text stays as it was raised.
"""

from __future__ import annotations

from collections.abc import Callable

_translation: Callable[[str], str] | None = None


def set_english_translation(translation: Callable[[str], str]) -> None:
    """Use ``translation`` (source text in, English out) for records."""

    global _translation
    _translation = translation


def english_text(message: object) -> str:
    """``message`` (a text or an exception) as it is written into a record."""

    text = str(message)
    return text if _translation is None else _translation(text)


__all__ = ["english_text", "set_english_translation"]
