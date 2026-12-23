"""Choosing the versions of the external programs a viewer command uses.

``SoftwareVersionSelector`` is the "软件版本（可选）" button beside a command:
its menu lists the versions used on this computer, any number of which can be
ticked. ``SoftwareVersionsDialog`` adds a version to that list or takes one off
it; the versions stated in an opened project are added by the main window.
Nothing here is required, and nothing is checked against the program.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Protocol

from PySide6.QtCore import QSignalBlocker, QSysInfo, Qt, Signal, Slot
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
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
from models.qcmodule import SoftwareVersion, unique_software, with_software

_MAX_TEXT_WIDTH = 460


class SoftwareLibrary(Protocol):
    """The versions used on this computer (``core.template_service``)."""

    def software_versions(self) -> tuple[SoftwareVersion, ...]: ...

    def add_software_versions(self, items: Iterable[SoftwareVersion]) -> bool: ...

    def remove_software_version(self, item: SoftwareVersion) -> bool: ...

    def replace_software_version(self, old: SoftwareVersion, new: SoftwareVersion) -> None: ...


def this_system() -> str:
    """The operating system of this computer, e.g. ``Ubuntu 22.04.4 LTS``."""

    return QSysInfo.prettyProductName()


def software_text(language: LanguageController, items) -> str:
    return language.list_separator().join(str(item) for item in items)


class SoftwareVersionsDialog(QDialog):
    """Add a program and its version, correct one, or take one off the list.

    Double-clicking an entry puts it in the fields to be corrected. That
    changes the list only: a command keeps the versions it states.
    """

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
        # Each can be typed or picked from what was used before.
        self.name_label, self.name_edit = QLabel(self), QComboBox(self)
        self.version_label, self.version_edit = QLabel(self), QComboBox(self)
        self.system_label, self.system_edit = QLabel(self), QComboBox(self)
        for label, edit, name in (
            (self.name_label, self.name_edit, "softwareName"),
            (self.version_label, self.version_edit, "softwareVersion"),
            (self.system_label, self.system_edit, "softwareSystem"),
        ):
            edit.setObjectName(name)
            edit.setEditable(True)
            edit.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
            protect_user_text(edit, "items")
        # The system is asked for, never assumed: the module may be written
        # here for viewers that run on another computer.
        self.system_button = QPushButton(self)
        self.system_button.setObjectName("softwareDetectSystem")
        self.system_button.setAutoDefault(False)
        self.system_button.clicked.connect(self.fill_system)
        system_row = QHBoxLayout()
        system_row.setSpacing(CONTROL_SPACING)
        system_row.addWidget(self.system_edit, 1)
        system_row.addWidget(self.system_button)
        form.addRow(self.name_label, self.name_edit)
        form.addRow(self.version_label, self.version_edit)
        form.addRow(self.system_label, system_row)
        layout.addLayout(form)
        self.error_label = QLabel(self)
        self.error_label.setWordWrap(True)
        set_label_tone(self.error_label, "error")
        self.error_label.hide()
        layout.addWidget(self.error_label)
        self._editing: SoftwareVersion | None = None
        self.edit_label = QLabel(self)
        self.edit_label.setProperty("role", "secondary")
        self.edit_label.setWordWrap(True)
        self.edit_label.hide()
        layout.addWidget(self.edit_label)
        add_row = QHBoxLayout()
        add_row.addStretch(1)
        self.cancel_button = QPushButton(self)
        self.cancel_button.setObjectName("softwareCancelEdit")
        self.cancel_button.setAutoDefault(False)
        self.cancel_button.clicked.connect(self.stop_editing)
        self.cancel_button.hide()
        add_row.addWidget(self.cancel_button)
        self.add_button = QPushButton(self)
        self.add_button.setObjectName("softwareAdd")
        set_button_role(self.add_button, "primary")
        self.add_button.setDefault(True)
        self.add_button.clicked.connect(self._submit)
        add_row.addWidget(self.add_button)
        layout.addLayout(add_row)
        self.list_label = QLabel(self)
        self.list_label.setProperty("role", "sectionTitle")
        layout.addWidget(self.list_label)
        self.list = QListWidget(self)
        self.list.setObjectName("softwareList")
        protect_user_text(self.list, "items")
        self.list.currentRowChanged.connect(self._update_remove_button)
        self.list.itemDoubleClicked.connect(self.edit)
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
        self._items: tuple[SoftwareVersion, ...] = ()
        self._fill()
        self.name_edit.currentTextChanged.connect(self._fill_versions)
        self.retranslate_ui()
        language.languageChanged.connect(self.retranslate_ui)
        self.resize(520, 460)

    def _fill(self) -> None:
        try:
            items = self.library.software_versions() if self.library is not None else ()
        except TemplateServiceError as exc:
            items = ()
            self._set_error(str(exc))
        self._items = items
        self.list.clear()
        for item in items:
            row = QListWidgetItem(str(item))
            row.setData(Qt.ItemDataRole.UserRole, item)
            self.list.addItem(row)
        self._offer(self.name_edit, (item.name for item in items))
        self._offer(self.system_edit, (item.system for item in items))
        self._fill_versions()

    @Slot()
    def _fill_versions(self, *_args) -> None:
        """The versions known of the program that is entered."""

        name = " ".join(self.name_edit.currentText().split()).casefold()
        self._offer(
            self.version_edit,
            (item.version for item in self._items if item.name.casefold() == name),
        )

    @Slot()
    def fill_system(self) -> None:
        """Enter the operating system of this computer."""

        self.system_edit.setCurrentText(this_system())

    @staticmethod
    def _offer(edit: QComboBox, choices: Iterable[str]) -> None:
        """Put ``choices`` in the list of ``edit``; what is typed stays."""

        typed = edit.currentText()
        with QSignalBlocker(edit):
            edit.clear()
            edit.addItems([text for text in dict.fromkeys(choices) if text])
            edit.setCurrentText(typed)

    def _set_error(self, message: str) -> None:
        self.error_label.setText(self.language.translate_source(message))
        self.error_label.setVisible(bool(message))

    def _entered(self) -> SoftwareVersion:
        return SoftwareVersion(
            self.name_edit.currentText(), self.version_edit.currentText(),
            self.system_edit.currentText(),
        )

    def _enter(self, name: str, version: str, system: str) -> None:
        self.name_edit.setCurrentText(name)
        self.version_edit.setCurrentText(version)
        self.system_edit.setCurrentText(system)

    @Slot()
    def _submit(self) -> None:
        if self._editing is None:
            self.add()
        else:
            self.save_edit()

    @Slot(QListWidgetItem)
    def edit(self, row: QListWidgetItem) -> None:
        """Put one entry of the list in the fields to be corrected."""

        item = row.data(Qt.ItemDataRole.UserRole)
        self._set_editing(item)
        self._enter(item.name, item.version, item.system)
        self.version_edit.setFocus()
        self.version_edit.lineEdit().selectAll()

    @Slot()
    def stop_editing(self) -> None:
        self._set_editing(None)
        self._enter("", "", "")

    @Slot()
    def save_edit(self) -> bool:
        """Correct the entry in the list; what commands state stays."""

        if self._editing is None or self.library is None:
            return False
        try:
            item = self._entered()
            self.library.replace_software_version(self._editing, item)
        except (ValueError, OSError, TemplateServiceError) as exc:
            self._set_error(str(exc))
            return False
        self.stop_editing()
        self._fill()
        for index in range(self.list.count()):
            if self.list.item(index).data(Qt.ItemDataRole.UserRole).key == item.key:
                self.list.setCurrentRow(index)
        return True

    def _set_editing(self, item: SoftwareVersion | None) -> None:
        self._editing = item
        self._set_error("")
        self.cancel_button.setVisible(item is not None)
        self.edit_label.setVisible(item is not None)
        self._update_remove_button()
        self._render_editing()

    def _render_editing(self) -> None:
        tr = self.language.tr
        editing = self._editing is not None
        self.add_button.setText(tr("software.save_edit" if editing else "software.add"))
        self.edit_label.setText(
            tr("software.editing", text=str(self._editing)) if editing else ""
        )

    @Slot()
    def _update_remove_button(self, *_args) -> None:
        self.remove_button.setEnabled(self.list.currentRow() >= 0 and self._editing is None)

    @Slot()
    def add(self) -> bool:
        """Remember what was typed and tick it for the command."""

        try:
            item = self._entered()
            if self.library is not None:
                self.library.add_software_versions((item,))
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
        self.version_edit.lineEdit().setPlaceholderText(tr("software.version_placeholder"))
        self.system_label.setText(tr("software.system"))
        self.system_edit.lineEdit().setPlaceholderText(tr("software.system_placeholder"))
        self.system_button.setText(tr("software.system_detect"))
        self.system_button.setToolTip(tr("software.system_detect_tip"))
        self.cancel_button.setText(tr("software.cancel_edit"))
        self._render_editing()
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
        selected = (
            with_software(self._selected, item) if chosen
            else tuple(known for known in self._selected if known.key != item.key)
        )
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
            # A bound slot: a lambda would keep this widget alive until the
            # dialog, its child, is destroyed, and delete it in the middle.
            dialog.chosen.connect(self._use)
            dialog.finished.connect(self._forget_dialog)
            self.dialog = dialog
        show_window(self.dialog)
        return self.dialog

    @Slot(object)
    def _use(self, item: SoftwareVersion) -> None:
        self._choose(item, True)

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
    "this_system",
]
