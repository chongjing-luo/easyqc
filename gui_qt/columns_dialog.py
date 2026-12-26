"""Standard transactional dialog around the column-layout draft editor."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QDialog, QDialogButtonBox, QVBoxLayout, QWidget

from gui_qt.independent_windows import make_independent
from gui_qt.theme import DIALOG_MARGINS, set_button_role
from gui_qt.columns_panel import ColumnsPanel
from gui_qt.i18n import LanguageController
from models.table_view_state import ColumnViewState


class ColumnsDialog(QDialog):
    """Emit one complete column draft; keep Reset and Cancel local."""

    applyRequested = Signal(object)

    def __init__(
        self,
        applied_state: ColumnViewState,
        default_state: ColumnViewState,
        parent: QWidget | None = None,
        *,
        language: LanguageController | None = None,
    ) -> None:
        super().__init__(parent)
        if not isinstance(applied_state, ColumnViewState) or not isinstance(
            default_state, ColumnViewState
        ):
            raise TypeError("ColumnsDialog requires ColumnViewState values")
        if set(applied_state.order) != set(default_state.order):
            raise ValueError("Applied and default column states must describe one table")
        self.setObjectName("columnsDialog")
        self.setWindowTitle("选择列")
        self.setAccessibleName("选择表格列")
        make_independent(self)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
        self._default_state = default_state
        self._apply_pending = False

        layout = QVBoxLayout(self)
        layout.setContentsMargins(*DIALOG_MARGINS)
        layout.setSpacing(12)
        self.editor = ColumnsPanel(
            applied_state,
            self,
            language=language,
        )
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
        self.apply_button.setAccessibleName("应用列设置草稿")
        self.cancel_button.setAccessibleName("取消列设置编辑")
        self.reset_button.setAccessibleName("恢复默认列设置")
        set_button_role(self.apply_button, "primary")
        self.apply_button.clicked.connect(self._request_apply)
        self.cancel_button.clicked.connect(self.reject)
        self.reset_button.clicked.connect(self._reset)
        self.resize(620, 560)

    def _reset(self) -> None:
        self.editor.set_state(self._default_state)
        self.editor.set_hide_empty(True)

    def _request_apply(self) -> None:
        if self._apply_pending:
            return
        self.editor.set_error("")
        self._apply_pending = True
        self.apply_button.setEnabled(False)
        self.applyRequested.emit(self.editor.state())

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


__all__ = ["ColumnsDialog"]
