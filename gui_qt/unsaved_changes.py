"""The question asked before unsaved edits are left: save, do not save, or stay."""

from __future__ import annotations

from typing import Literal

from PySide6.QtWidgets import QMessageBox, QWidget

from gui_qt.i18n import LanguageController


def ask_unsaved(
    parent: QWidget, language: LanguageController, name: str
) -> Literal["save", "discard", "cancel"]:
    """Ask what to do with the unsaved edits of ``name``.

    ``cancel`` (also Esc) keeps editing. The caller saves, and stays when the
    save fails.
    """

    box = QMessageBox(parent)
    box.setIcon(QMessageBox.Icon.Question)
    box.setWindowTitle(language.tr("unsaved.title"))
    box.setText(language.tr("unsaved.text", name=name))
    buttons = {
        QMessageBox.StandardButton.Save: ("save", "unsaved.save"),
        QMessageBox.StandardButton.Discard: ("discard", "unsaved.discard"),
        QMessageBox.StandardButton.Cancel: ("cancel", "unsaved.keep"),
    }
    for button, (_choice, text) in buttons.items():
        box.addButton(button).setText(language.tr(text))
    box.setDefaultButton(QMessageBox.StandardButton.Save)
    answer = box.exec()
    return buttons.get(answer, ("cancel", ""))[0]


__all__ = ["ask_unsaved"]
