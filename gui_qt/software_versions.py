"""Choosing the versions of the external programs a viewer command uses.

``SoftwareVersionSelector`` is the "软件版本（可选）" button beside a command:
its menu lists the versions entered on this computer, any number of which can
be ticked. ``SoftwareVersionsDialog`` adds a version to that list or takes one
off it. Nothing here is required, and nothing is checked against the program.
"""

from __future__ import annotations

from typing import Protocol

from PySide6.QtCore import Qt, Signal, Slot
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QPushButton,
    QSizePolicy,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from core.template_service import TemplateServiceError
from gui_qt.field_help import install_field_help
from gui_qt.i18n import LanguageController, protect_user_text
from gui_qt.independent_windows import make_independent, show_window
from gui_qt.theme import CONTROL_SPACING, set_button_role, set_label_tone, set_tool_button
from models.qcmodule import SoftwareVersion, unique_software

_MAX_TEXT_WIDTH = 460


class SoftwareLibrary(Protocol):
    """The versions entered on this computer (``core.template_service``)."""

    def software_versions(self) -> tuple[SoftwareVersion, ...]: ...

    def add_software_version(self, item: SoftwareVersion) -> bool: ...

    def remove_software_version(self, item: SoftwareVersion) -> bool: ...


def software_text(language: LanguageController, items) -> str:
    return language.list_separator().join(str(item) for item in items)


class SoftwareVersionsDialog(QDialog):
    """Add a program and its version, or take one off the list."""

    chosen = Signal(object)  # SoftwareVersion: added, to be ticked for the command

    def __init__(
        self,
        language: LanguageController,
        library: SoftwareLibrary | None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.language = language
        self.library = library
        self.setObjectName("softwareVersionsDialog")
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
        make_independent(self)
        layout = QVBoxLayout(self)
        layout.setSpacing(CONTROL_SPACING)
        form = QFormLayout()
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        self.name_label = QLabel(self)
        self.name_edit = QComboBox(self)
        self.name_edit.setObjectName("softwareName")
        self.name_edit.setEditable(True)
        self.name_edit.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        protect_user_text(self.name_edit, "items")
        self.version_label = QLabel(self)
        self.version_edit = QLineEdit(self)
        self.version_edit.setObjectName("softwareVersion")
        protect_user_text(self.version_edit, "text")
        form.addRow(self.name_label, self.name_edit)
        form.addRow(self.version_label, self.version_edit)
        layout.addLayout(form)
        self.error_label = QLabel(self)
        self.error_label.setWordWrap(True)
        set_label_tone(self.error_label, "error")
        self.error_label.hide()
        layout.addWidget(self.error_label)
        add_row = QHBoxLayout()
        add_row.addStretch(1)
        self.add_button = QPushButton(self)
        self.add_button.setObjectName("softwareAdd")
        set_button_role(self.add_button, "primary")
        self.add_button.setDefault(True)
        self.add_button.clicked.connect(self.add)
        add_row.addWidget(self.add_button)
        layout.addLayout(add_row)
        self.list_label = QLabel(self)
        self.list_label.setProperty("role", "sectionTitle")
        layout.addWidget(self.list_label)
        self.list = QListWidget(self)
        self.list.setObjectName("softwareList")
        protect_user_text(self.list, "items")
        self.list.currentRowChanged.connect(
            lambda row: self.remove_button.setEnabled(row >= 0)
        )
        layout.addWidget(self.list, 1)
        self.hint_label = QLabel(self)
        self.hint_label.setProperty("role", "secondary")
        self.hint_label.setWordWrap(True)
        layout.addWidget(self.hint_label)
        bottom = QHBoxLayout()
        self.remove_button = QPushButton(self)
        self.remove_button.setObjectName("softwareRemove")
        set_tool_button(self.remove_button, "trash")
        self.remove_button.setAutoDefault(False)
        self.remove_button.setEnabled(False)
        self.remove_button.clicked.connect(self.remove)
        bottom.addWidget(self.remove_button)
        bottom.addStretch(1)
        self.buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close, self)
        self.buttons.rejected.connect(self.reject)
        bottom.addWidget(self.buttons)
        layout.addLayout(bottom)
        self._fill()
        self.name_edit.setCurrentText("")
        self.retranslate_ui()
        language.languageChanged.connect(self.retranslate_ui)
        self.resize(460, 420)

    def _fill(self) -> None:
        try:
            items = self.library.software_versions() if self.library is not None else ()
        except TemplateServiceError as exc:
            items = ()
            self._set_error(str(exc))
        self.list.clear()
        for item in items:
            row = QListWidgetItem(str(item))
            row.setData(Qt.ItemDataRole.UserRole, item)
            self.list.addItem(row)
        typed = self.name_edit.currentText()
        self.name_edit.clear()
        self.name_edit.addItems(list(dict.fromkeys(item.name for item in items)))
        self.name_edit.setCurrentText(typed)

    def _set_error(self, message: str) -> None:
        self.error_label.setText(self.language.translate_source(message))
        self.error_label.setVisible(bool(message))

    @Slot()
    def add(self) -> bool:
        """Remember what was typed and tick it for the command."""

        try:
            item = SoftwareVersion(self.name_edit.currentText(), self.version_edit.text())
            if self.library is not None:
                self.library.add_software_version(item)
        except (ValueError, OSError, TemplateServiceError) as exc:
            self._set_error(str(exc))
            return False
        self.chosen.emit(item)
        self.accept()
        return True

    @Slot()
    def remove(self) -> bool:
        row = self.list.currentItem()
        if row is None or self.library is None:
            return False
        try:
            self.library.remove_software_version(row.data(Qt.ItemDataRole.UserRole))
        except (ValueError, OSError, TemplateServiceError) as exc:
            self._set_error(str(exc))
            return False
        self._fill()
        return True

    def retranslate_ui(self, *_args) -> None:
        tr = self.language.tr
        self.setWindowTitle(tr("software.dialog_title"))
        self.name_label.setText(tr("software.name"))
        self.name_edit.lineEdit().setPlaceholderText(tr("software.name_placeholder"))
        self.version_label.setText(tr("software.version"))
        self.version_edit.setPlaceholderText(tr("software.version_placeholder"))
        self.add_button.setText(tr("software.add"))
        self.list_label.setText(tr("software.list"))
        self.hint_label.setText(tr("software.list_hint"))
        self.remove_button.setText(tr("software.remove"))
        self.buttons.button(QDialogButtonBox.StandardButton.Close).setText(tr("debug.close"))


class SoftwareVersionSelector(QWidget):
    """The versions one command states; empty is the normal case."""

    changed = Signal()

    def __init__(
        self,
        language: LanguageController,
        library: SoftwareLibrary | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.language = language
        self.library = library
        self._selected: tuple[SoftwareVersion, ...] = ()
        self.dialog: SoftwareVersionsDialog | None = None
        self.setObjectName("softwareVersionSelector")
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(CONTROL_SPACING)
        self.label = QLabel(self)
        self.button = QToolButton(self)
        self.button.setObjectName("softwareVersionButton")
        self.button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.button.setMinimumWidth(200)
        self.button.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        set_tool_button(self.button, "layers")
        protect_user_text(self.button, "text", "toolTip")
        self.menu = QMenu(self.button)
        self.menu.aboutToShow.connect(self.fill_menu)
        self.button.setMenu(self.menu)
        layout.addWidget(self.label)
        layout.addWidget(self.button)
        layout.addStretch(1)
        install_field_help(self.button, "help.module.software", language)
        self.retranslate_ui()

    def selected(self) -> tuple[SoftwareVersion, ...]:
        return self._selected

    def set_selected(self, items) -> None:
        """Show ``items`` without reporting a change."""

        self._selected = unique_software(items)
        self._render()

    def _choose(self, item: SoftwareVersion, chosen: bool) -> None:
        kept = tuple(known for known in self._selected if known.key != item.key)
        selected = (*kept, item) if chosen else kept
        if selected != self._selected:
            self._selected = selected
            self._render()
            self.changed.emit()

    @Slot()
    def fill_menu(self) -> None:
        tr = self.language.tr
        menu = self.menu
        menu.clear()
        try:
            known = self.library.software_versions() if self.library is not None else ()
        except TemplateServiceError as exc:
            known = ()
            broken = menu.addAction(self.language.translate_source(str(exc)))
            broken.setEnabled(False)
        # A module from elsewhere names versions this computer's list lacks.
        items = sorted(unique_software((*self._selected, *known)), key=lambda item: item.key)
        chosen = {item.key for item in self._selected}
        for item in items:
            action = menu.addAction(str(item))
            protect_user_text(action, "text")
            action.setCheckable(True)
            action.setChecked(item.key in chosen)
            action.toggled.connect(lambda on, value=item: self._choose(value, on))
        if not items:
            menu.addAction(tr("software.menu_empty")).setEnabled(False)
        menu.addSeparator()
        menu.addAction(tr("software.menu_edit")).triggered.connect(
            lambda _checked=False: self.open_dialog()
        )

    def open_dialog(self) -> SoftwareVersionsDialog:
        if self.dialog is None:
            dialog = SoftwareVersionsDialog(self.language, self.library, self)
            dialog.chosen.connect(lambda item: self._choose(item, True))
            dialog.finished.connect(self._forget_dialog)
            self.dialog = dialog
        show_window(self.dialog)
        return self.dialog

    @Slot()
    def _forget_dialog(self, *_args) -> None:
        self.dialog = None

    def close_dialog(self) -> None:
        if self.dialog is not None:
            self.dialog.reject()

    def _render(self) -> None:
        text = software_text(self.language, self._selected)
        self.button.setText(
            self.button.fontMetrics().elidedText(
                text or self.language.tr("software.none"),
                Qt.TextElideMode.ElideRight, _MAX_TEXT_WIDTH,
            )
        )
        self.button.setToolTip(text)

    def retranslate_ui(self) -> None:
        self.label.setText(self.language.tr("software.label"))
        self._render()


__all__ = [
    "SoftwareLibrary",
    "SoftwareVersionSelector",
    "SoftwareVersionsDialog",
    "software_text",
]
