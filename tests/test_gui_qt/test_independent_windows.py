"""Independent windows keep all their title-bar buttons."""

from __future__ import annotations

import re
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog, QWidget

from gui_qt.independent_windows import make_independent

GUI = Path(__file__).resolve().parents[2] / "gui_qt"


def test_an_independent_window_has_every_title_bar_button(qtbot) -> None:
    owner = QWidget()
    qtbot.addWidget(owner)

    dialog = make_independent(QDialog(owner))

    flags = dialog.windowFlags()
    for wanted in (
        Qt.WindowType.WindowTitleHint,
        Qt.WindowType.WindowSystemMenuHint,
        Qt.WindowType.WindowMinimizeButtonHint,
        Qt.WindowType.WindowMaximizeButtonHint,
        Qt.WindowType.WindowCloseButtonHint,
    ):
        assert flags & wanted, wanted
    assert not flags & Qt.WindowType.WindowContextHelpButtonHint
    assert dialog.windowType() == Qt.WindowType.Window
    assert not dialog.isModal()
    assert dialog.windowModality() == Qt.WindowModality.NonModal


def test_no_window_flag_is_taken_away_with_a_complement() -> None:
    """On Windows, from Python 3.11 on, ``~flag`` loses the high flag bits.

    The highest window flag is negative there, so Python takes the mask for 25
    bits wide; WindowCloseButtonHint is bit 27. The close button was gray.
    The tests on Windows run with Python 3.10, where this does not happen.
    """

    found = [
        f"{path.name}:{number}"
        for path in sorted(GUI.rglob("*.py"))
        for number, line in enumerate(
            path.read_text(encoding="utf-8").splitlines(), start=1
        )
        if re.search(r"~\s*\(?\s*(Qt\.WindowType\.|_WINDOW_FLAGS)", line)
    ]

    assert found == []
