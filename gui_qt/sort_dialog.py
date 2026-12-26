"""Standard transactional dialog around the ordered sort draft editor."""

from __future__ import annotations

from collections import Counter

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QDialog, QDialogButtonBox, QVBoxLayout, QWidget

from gui_qt.independent_windows import make_independent
from gui_qt.theme import DIALOG_MARGINS, set_button_role
from gui_qt.sort_panel import SortPanel
from models.table_view_state import SortRule


def duplicate_sort_columns(rules: tuple[SortRule, ...]) -> list[str]:
    """Columns named by more than one sort rule, in sorted order.

    A formula rule has no column of its own (``column == ""``), and neither
    has a formula row still waiting for its text, so neither repeats a column.
    The view service judges those rules.
    """

    return sorted(
        column
        for column, count in Counter(
            rule.column for rule in rules if not rule.formula and rule.column
        ).items()
        if count > 1
    )


class SortDialog(QDialog):
    """Emit one complete sort draft; never mutate applied Table state itself."""

    applyRequested = Signal(object)

    def __init__(
        self,
        columns: tuple[str, ...],
        applied_rules: tuple[SortRule, ...],
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        if not all(isinstance(rule, SortRule) for rule in applied_rules):
            raise TypeError("SortDialog requires SortRule values")
        self.setObjectName("sortDialog")
        self.setWindowTitle("排序行")
        self.setAccessibleName("排序表格行")
        make_independent(self)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
        self._apply_pending = False

        layout = QVBoxLayout(self)
        layout.setContentsMargins(*DIALOG_MARGINS)
        layout.setSpacing(12)
        self.editor = SortPanel(tuple(columns), self)
        self.editor.set_rules(tuple(applied_rules))
        layout.addWidget(self.editor, 1)

        buttons = (
            QDialogButtonBox.StandardButton.Apply
            | QDialogButtonBox.StandardButton.Cancel
            | QDialogButtonBox.StandardButton.Reset
        )
        self.button_box = QDialogButtonBox(buttons, self)
        layout.addWidget(self.button_box)
        self.apply_button = self.button_box.button(
            QDialogButtonBox.StandardButton.Apply
        )
        self.cancel_button = self.button_box.button(
            QDialogButtonBox.StandardButton.Cancel
        )
        self.reset_button = self.button_box.button(
            QDialogButtonBox.StandardButton.Reset
        )
        self.apply_button.setText("应用")
        self.cancel_button.setText("取消")
        self.reset_button.setText("重置")
        self.apply_button.setAccessibleName("应用排序草稿")
        self.cancel_button.setAccessibleName("取消排序编辑")
        self.reset_button.setAccessibleName("清空排序草稿")
        set_button_role(self.apply_button, "primary")
        self.apply_button.clicked.connect(self._request_apply)
        self.cancel_button.clicked.connect(self.reject)
        self.reset_button.clicked.connect(
            lambda _checked=False: self.editor.set_rules(())
        )
        self.resize(760, 480)

    def _request_apply(self) -> None:
        if self._apply_pending:
            return
        rules = self.editor.rules()
        duplicates = duplicate_sort_columns(rules)
        if duplicates:
            self.set_error(
                "每一列只能用于一条排序规则：" + ", ".join(duplicates)
            )
            return
        self.editor.set_error("")
        self._apply_pending = True
        self.apply_button.setEnabled(False)
        self.applyRequested.emit(rules)

    def set_error(self, message: str) -> None:
        self._apply_pending = False
        self.apply_button.setEnabled(True)
        self.editor.set_error(message)

    def complete_apply(self) -> None:
        if self._apply_pending:
            self.accept()

    def reject(self) -> None:
        self._apply_pending = False
        super().reject()


__all__ = ["SortDialog", "duplicate_sort_columns"]
