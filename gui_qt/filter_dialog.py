"""Standard transactional dialog around the typed grouped filter editor."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QDialog, QDialogButtonBox, QVBoxLayout, QWidget

from gui_qt.independent_windows import make_independent
from gui_qt.theme import DIALOG_MARGINS, set_button_role
from gui_qt.filter_panel import FilterPanel
from models.table_view_state import ColumnProfile, FilterExpression


class FilterDialog(QDialog):
    """Emit one complete filter draft; never mutate applied Table state itself."""

    applyRequested = Signal(object)

    def __init__(
        self,
        profiles: tuple[ColumnProfile, ...],
        applied_filter: FilterExpression,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        if not isinstance(applied_filter, FilterExpression):
            raise TypeError("FilterDialog requires a FilterExpression")
        self.setObjectName("filterDialog")
        self.setWindowTitle("筛选行")
        self.setAccessibleName("筛选表格行")
        make_independent(self)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
        self._apply_pending = False

        layout = QVBoxLayout(self)
        layout.setContentsMargins(*DIALOG_MARGINS)
        layout.setSpacing(12)
        self.editor = FilterPanel(profiles, self)
        self.editor.set_expression(applied_filter)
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
        self.apply_button.setAccessibleName("应用筛选草稿")
        self.cancel_button.setAccessibleName("取消筛选编辑")
        self.reset_button.setAccessibleName("重置筛选草稿")

        set_button_role(self.apply_button, "primary")
        self.apply_button.clicked.connect(self._request_apply)
        self.cancel_button.clicked.connect(self.reject)
        self.reset_button.clicked.connect(self.editor.reset_draft)
        self.resize(840, 620)

    def _request_apply(self) -> None:
        if self._apply_pending:
            return
        self.editor.clear_errors()
        expression = self.editor.expression()
        self._apply_pending = True
        self.apply_button.setEnabled(False)
        self.applyRequested.emit(expression)

    def set_error(
        self,
        message: str,
        *,
        group_id: str | None = None,
        condition_id: str | None = None,
    ) -> None:
        self._apply_pending = False
        self.apply_button.setEnabled(True)
        self.editor.set_error(
            message,
            group_id=group_id,
            condition_id=condition_id,
        )

    def complete_apply(self) -> None:
        if self._apply_pending:
            self.accept()

    def reject(self) -> None:
        self._apply_pending = False
        super().reject()


__all__ = ["FilterDialog"]
