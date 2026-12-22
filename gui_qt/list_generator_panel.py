"""Code source of the QC list import page: code that makes the list.

The code box, its templates and its window are the shared ``CodeEditor``. The
import page runs the code through 「读取并预览」.
"""

from __future__ import annotations

from typing import Callable

from core.list_generator import ListGeneratorResult
from gui_qt.code_templates import LANGUAGE_LABELS, CodeEditor
from gui_qt.i18n import (
    ENGLISH_TEXTS,
    get_or_create_language_controller,
    translate_ui_text,
)

MAX_SOURCE_DETAIL = 4000


def _tr(key: str, **values: object) -> str:
    return get_or_create_language_controller().tr(key, **values)


class ListGeneratorEditor(CodeEditor):
    """Write the code that builds a QC list draft (Python or Shell)."""

    def hint_text(self) -> str:
        return _tr(f"listgen.hint.{self.code_language}")

    def placeholder_text(self) -> str:
        return _tr(f"listgen.placeholder.{self.code_language}")

    def set_running(self, running: bool) -> None:
        super().set_running(running)
        if self.running:
            self.set_status(_tr("listgen.running"))
        elif self.status_label.text() == _tr("listgen.running"):
            # The run ended without a result to show (e.g. a settings error).
            self.clear_result()

    def show_result(self, result: ListGeneratorResult) -> None:
        """Show what the last run printed and how it ended."""

        seconds = f"{result.elapsed:.2f}"
        language = LANGUAGE_LABELS.get(result.language, result.language)
        if result.cancelled:
            status = _tr("listgen.result.stopped", language=language)
        elif result.ok:
            status = _tr(
                "listgen.result.done",
                language=language,
                seconds=seconds,
                rows=f"{len(result.frame):,}",
                columns=f"{len(result.frame.columns):,}",
                detected=_tr(f"listgen.detected.{result.detected}"),
            )
        else:
            status = _tr("listgen.result.failed", language=language, seconds=seconds)
        self.set_status(status)
        parts = [translate_ui_text(note) for note in result.notes]
        if result.output.strip():
            parts.append(result.output.rstrip())
        if result.error and not result.cancelled:
            # The full error (a traceback for Python) sits next to the code.
            parts.append(translate_ui_text(result.error.rstrip()))
        # An error is the last thing printed; everything else reads from the top.
        self.show_output("\n".join(parts), at_end=bool(result.error) and not result.cancelled)

    def source_description(self) -> tuple[str, str]:
        """(short name, detail) of the code for the draft summary."""

        detail = self.code().strip()
        if len(detail) > MAX_SOURCE_DETAIL:
            detail = detail[:MAX_SOURCE_DETAIL] + "…"
        return self._source_label(_tr), detail

    def journal_description(self) -> tuple[str, str]:
        """(short name, complete code) for the work journal, in English."""

        label = self._source_label(ENGLISH_TEXTS.tr)
        code = self.code().strip("\n")
        return label, f"{label}\n{code}"

    def _source_label(self, tr: Callable[..., str]) -> str:
        language = LANGUAGE_LABELS[self.code_language]
        template = self.loaded_template()
        if template is not None and template.code == self.code():
            return tr("journal.source.code_template", language=language, name=template.name)
        return tr("journal.source.code", language=language)


__all__ = ["ListGeneratorEditor"]
