"""Window that chooses the order of a module's QC list."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QButtonGroup,
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QRadioButton,
    QVBoxLayout,
    QWidget,
)

from core.module_order import (
    ORDER_COLUMNS,
    ORDER_LIST,
    ORDER_RANDOM,
    ModuleOrder,
    new_seed,
)
from gui_qt.i18n import LanguageController
from gui_qt.independent_windows import make_independent
from gui_qt.sort_dialog import duplicate_sort_columns
from gui_qt.sort_panel import SortPanel
from gui_qt.theme import DIALOG_MARGINS, MessageLabel, set_button_role


class ModuleOrderDialog(QDialog):
    """Emits one complete ``ModuleOrder``; the module page saves it."""

    applyRequested = Signal(object)

    def __init__(
        self,
        columns: tuple[str, ...],
        order: ModuleOrder,
        language: LanguageController,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("moduleOrderDialog")
        self._language = language
        self._seed = order.seed if order.mode == ORDER_RANDOM else new_seed()
        make_independent(self)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(*DIALOG_MARGINS)
        layout.setSpacing(8)
        self.mode_group = QButtonGroup(self)
        self.mode_buttons: dict[str, QRadioButton] = {}
        self._hints: dict[str, QLabel] = {}
        for mode in (ORDER_LIST, ORDER_RANDOM, ORDER_COLUMNS):
            button = QRadioButton(self)
            hint = QLabel(self)
            hint.setProperty("role", "secondary")
            hint.setWordWrap(True)
            hint.setIndent(24)
            self.mode_group.addButton(button)
            self.mode_buttons[mode] = button
            self._hints[mode] = hint
            layout.addWidget(button)
            layout.addWidget(hint)
            if mode == ORDER_RANDOM:
                # Only for a list that is shuffled already: choosing "random"
                # shuffles it anyway.
                self.reshuffle_row = QWidget(self)
                row = QHBoxLayout(self.reshuffle_row)
                row.setContentsMargins(24, 0, 0, 0)
                self.reshuffle_button = QPushButton(self.reshuffle_row)
                self.reshuffled_label = QLabel(self.reshuffle_row)
                self.reshuffled_label.setProperty("role", "secondary")
                self.reshuffled_label.hide()
                row.addWidget(self.reshuffle_button)
                row.addWidget(self.reshuffled_label)
                row.addStretch(1)
                layout.addWidget(self.reshuffle_row)
                self.reshuffle_row.setVisible(order.mode == ORDER_RANDOM)
        self.sort_panel = SortPanel(columns, self)
        layout.addWidget(self.sort_panel, 1)
        self.space = QWidget(self)
        layout.addWidget(self.space, 1)
        self.error_label = MessageLabel("", self)
        self.error_label.setObjectName("moduleOrderError")
        self.error_label.setProperty("role", "error")
        self.error_label.setWordWrap(True)
        self.error_label.hide()
        layout.addWidget(self.error_label)

        self.button_box = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Apply | QDialogButtonBox.StandardButton.Cancel, self
        )
        layout.addWidget(self.button_box)
        self.apply_button = self.button_box.button(QDialogButtonBox.StandardButton.Apply)
        self.cancel_button = self.button_box.button(QDialogButtonBox.StandardButton.Cancel)
        set_button_role(self.apply_button, "primary")

        self.reshuffle_button.clicked.connect(self._reshuffle)
        self.apply_button.clicked.connect(self._request_apply)
        self.cancel_button.clicked.connect(self.reject)
        self.mode_group.buttonToggled.connect(lambda *_: self._show_mode())

        gone = sorted(
            {rule.column for rule in order.sort_rules if not rule.formula} - set(columns)
        )
        self.sort_panel.set_rules(
            tuple(rule for rule in order.sort_rules if rule.formula or rule.column in columns)
        )
        self.mode_buttons[order.mode].setChecked(True)
        self.retranslate_ui()
        language.register_root(self)
        language.languageChanged.connect(self.retranslate_ui)
        self._show_mode()
        if gone:
            self.set_error(
                language.tr("order.columns_gone", names=language.list_separator().join(gone))
            )
        self.resize(720, 560)

    def retranslate_ui(self, _language: str | None = None) -> None:
        tr = self._language.tr
        self.setWindowTitle(tr("order.title"))
        for mode, button in self.mode_buttons.items():
            button.setText(tr(f"order.mode.{mode}"))
            self._hints[mode].setText(tr(f"order.hint.{mode}"))
        self.reshuffle_button.setText(tr("order.reshuffle"))
        self.apply_button.setText(tr("order.apply"))
        self.cancel_button.setText(tr("order.cancel"))
        self.reshuffled_label.setText(tr("order.reshuffled"))

    @property
    def mode(self) -> str:
        return next(mode for mode, button in self.mode_buttons.items() if button.isChecked())

    def order(self) -> ModuleOrder:
        """The chosen order; ``ValueError`` while no sort rule is given."""

        if self.mode == ORDER_COLUMNS:
            return ModuleOrder(ORDER_COLUMNS, self.sort_panel.rules())
        return ModuleOrder(self.mode, seed=self._seed if self.mode == ORDER_RANDOM else 0)

    def _show_mode(self) -> None:
        if self.mode_group.checkedButton() is None:
            return
        self.reshuffle_row.setEnabled(self.mode == ORDER_RANDOM)
        columns = self.mode == ORDER_COLUMNS
        self.sort_panel.setVisible(columns)
        self.space.setVisible(not columns)
        if columns and not self.sort_panel.rule_rows:
            self.sort_panel.add_rule()

    def _reshuffle(self) -> None:
        self._seed = new_seed()
        self.reshuffled_label.show()

    def _request_apply(self) -> None:
        if self.mode == ORDER_COLUMNS:
            duplicates = duplicate_sort_columns(self.sort_panel.rules())
            if duplicates:
                self.set_error("每一列只能用于一条排序规则：" + ", ".join(duplicates))
                return
        try:
            order = self.order()
        except ValueError as exc:
            self.set_error(str(exc))
            return
        self.set_error("")
        self.applyRequested.emit(order)

    def set_error(self, message: str) -> None:
        self.error_label.setText(message)
        self.error_label.setVisible(bool(message))


__all__ = ["ModuleOrderDialog"]
