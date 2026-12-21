"""Ask for a rater when QC is started for a module that has none.

Without a rater a QC session cannot save ratings (they are filed per rater),
so starting one used to open a silently read-only window (Patterns reviewer
R2-10b).  This dialog lets the user type the rater right there; it is saved to
the module before QC starts.  Opening read-only and cancelling remain
available.  The buttons keep one fixed order on every platform: the
alternative on the left, Cancel and the primary action on the right.
"""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from core.rating_identity import RATER_MAX_LENGTH, RatingIdentityError, validate_rater
from gui_qt.i18n import LanguageController, protect_user_text
from gui_qt.theme import set_button_role


class QtMissingRaterDialog(QDialog):
    """Enter a rater, open read-only, or cancel.

    ``choice`` is ``"save"`` (the rater was stored through ``save_rater``),
    ``"read_only"`` or ``"cancel"``.
    """

    def __init__(
        self,
        module_label: str,
        *,
        save_rater: Callable[[str], None],
        language: LanguageController,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        if not callable(save_rater):
            raise TypeError("save_rater must be callable")
        self.language = language
        self._save_rater = save_rater
        self.choice = "cancel"
        tr = language.tr

        self.setObjectName("missingRaterDialog")
        self.setWindowTitle(tr("qc.rater_missing.title"))
        self.setModal(True)
        self.setMinimumWidth(440)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 16, 18, 14)
        layout.setSpacing(10)

        self.message_label = QLabel(
            tr("qc.rater_missing.text", module=module_label), self
        )
        self.message_label.setWordWrap(True)
        protect_user_text(self.message_label, "text")
        layout.addWidget(self.message_label)

        field_row = QHBoxLayout()
        field_row.setSpacing(8)
        self.rater_label = QLabel(tr("qc.rater_missing.label"), self)
        self.rater_edit = QLineEdit(self)
        self.rater_edit.setObjectName("missingRaterEdit")
        self.rater_edit.setMaxLength(RATER_MAX_LENGTH)
        self.rater_edit.setPlaceholderText(tr("qc.rater_missing.placeholder"))
        self.rater_edit.setAccessibleName(tr("qc.rater_missing.label"))
        protect_user_text(self.rater_edit, "text")
        self.rater_label.setBuddy(self.rater_edit)
        field_row.addWidget(self.rater_label)
        field_row.addWidget(self.rater_edit, 1)
        layout.addLayout(field_row)

        self.rule_label = QLabel(tr("qc.rater_missing.rule"), self)
        self.rule_label.setWordWrap(True)
        self.rule_label.setProperty("role", "tertiary")
        layout.addWidget(self.rule_label)

        self.error_label = QLabel("", self)
        self.error_label.setWordWrap(True)
        self.error_label.setProperty("role", "error")
        self.error_label.hide()
        layout.addWidget(self.error_label)

        button_row = QHBoxLayout()
        button_row.setSpacing(8)
        self.read_only_button = QPushButton(tr("qc.rater_missing.read_only"), self)
        self.cancel_button = QPushButton(tr("qc.rater_missing.cancel"), self)
        self.save_button = QPushButton(tr("qc.rater_missing.save"), self)
        set_button_role(self.read_only_button, "secondary")
        set_button_role(self.cancel_button, "secondary")
        set_button_role(self.save_button, "primary")
        for button in (self.read_only_button, self.cancel_button):
            button.setAutoDefault(False)
        self.save_button.setDefault(True)
        button_row.addWidget(self.read_only_button)
        button_row.addStretch(1)
        button_row.addWidget(self.cancel_button)
        button_row.addWidget(self.save_button)
        layout.addLayout(button_row)

        self.rater_edit.textChanged.connect(self._update_state)
        self.rater_edit.returnPressed.connect(self._save)
        self.save_button.clicked.connect(self._save)
        self.read_only_button.clicked.connect(self._open_read_only)
        self.cancel_button.clicked.connect(self.reject)
        self._update_state()
        self.rater_edit.setFocus(Qt.OtherFocusReason)

    def rater(self) -> str:
        return self.rater_edit.text().strip()

    def _rater_is_valid(self, rater: str) -> bool:
        try:
            validate_rater(rater)
        except RatingIdentityError:
            return False
        return True

    def _update_state(self, _text: str = "") -> None:
        rater = self.rater()
        invalid = bool(rater) and not self._rater_is_valid(rater)
        self.save_button.setEnabled(bool(rater) and not invalid)
        self.rule_label.setText(
            self.language.tr(
                "qc.rater_missing.invalid" if invalid else "qc.rater_missing.rule"
            )
        )
        self.rule_label.setProperty("role", "error" if invalid else "tertiary")
        self.rule_label.style().unpolish(self.rule_label)
        self.rule_label.style().polish(self.rule_label)
        self.error_label.hide()

    def _save(self) -> None:
        if not self.save_button.isEnabled():
            return
        try:
            self._save_rater(self.rater())
        except Exception as exc:
            self.error_label.setText(
                self.language.translate_source(str(exc).strip() or type(exc).__name__)
            )
            self.error_label.show()
            return
        self.choice = "save"
        self.accept()

    def _open_read_only(self) -> None:
        self.choice = "read_only"
        self.accept()


__all__ = ["QtMissingRaterDialog"]
