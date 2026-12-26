"""Shared editor for per-group viewer commands with individual shell modes."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from PySide6.QtCore import Qt, Signal, Slot
from PySide6.QtWidgets import (
    QHBoxLayout,
    QGridLayout,
    QLabel,
    QPushButton,
    QFrame,
    QMessageBox,
    QSizePolicy,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from core.code_executor import (
    CodeExecutor,
    default_command_mode,
    direct_mode_shell_syntax_warning,
    split_multicmd_segments,
    split_multicmd_template,
)
from core.script_command import NAMES as LANGUAGE_NAMES, parse_script
from gui_qt.command_debug_dialog import (
    NEW_GROUP,
    CommandDebugSource,
    DraftRunner,
    QtCommandDebugDialog,
)
from gui_qt.field_help import install_field_help
from gui_qt.i18n import LanguageController, protect_user_text
from gui_qt.theme import CONTROL_HEIGHT, CONTROL_SPACING, code_font, set_button_role
from gui_qt.software_versions import SoftwareLibrary, software_text
from models.qcmodule import (
    CommandGroup,
    QCModule,
    SoftwareVersion,
    ordered_command_groups,
    unique_software,
)

# Below this many pixels for the command summary, a row wraps onto two lines.
_MIN_SUMMARY_WIDTH = 160


def confirm_command_group_syntax(
    parent: QWidget,
    language: LanguageController,
    groups: tuple[tuple[str, str], ...],
) -> bool | None:
    """Confirm all direct-mode warnings once; None cancels, False needs no consent.

    Input includes blank visible cards so reported numbers match the editor.
    This function only shows a dialog; it never changes or saves the draft.
    """
    warnings = []
    for index, (code, mode) in enumerate(groups, start=1):
        warning = direct_mode_shell_syntax_warning(code, mode)
        if warning:
            label = language.tr("cross.command_group", index=index)
            warnings.append(f"{label}: {language.translate_source(warning)}")
    if not warnings:
        return False
    answer = QMessageBox.question(
        parent,
        language.translate_source("Shell 语法警告"),
        "\n\n".join(warnings) + "\n\n"
        + language.translate_source("仍要保存该模块吗？"),
    )
    return True if answer == QMessageBox.Yes else None


class _CommandGroupCard(QFrame):
    """One command group as a single row: number, mode, summary and actions.

    The command itself is edited in the debug window (``debug_button``); the
    row only shows its first line and the software versions stated for it.
    ``values()`` and ``software`` are what is saved.
    """

    def __init__(
        self,
        language: LanguageController,
        index: int,
        code: str,
        interper: str,
        parent: QWidget | None = None,
        software: tuple[SoftwareVersion, ...] = (),
    ) -> None:
        super().__init__(parent)
        if interper not in ("direct", "shell"):
            raise ValueError(f"invalid command group interper: {interper!r}")
        self.language = language
        self._code = code
        self._interper = interper
        self._software = unique_software(software)
        self._index = index
        self.setObjectName("moduleCommandCard")
        self.setProperty("surface", "subtle")
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Maximum)
        self.grid = QGridLayout(self)
        self.grid.setContentsMargins(12, 8, 8, 8)
        self.grid.setHorizontalSpacing(CONTROL_SPACING)
        self.grid.setVerticalSpacing(4)
        self._stacked: bool | None = None

        self.index_label = QLabel(self)
        self.index_label.setProperty("role", "sectionTitle")
        self.mode_label = QLabel(self)
        self.mode_label.setObjectName("moduleCommandMode")
        self.mode_label.setProperty("role", "pill")
        self.summary_label = QLabel(self)
        self.summary_label.setObjectName("moduleCommandSummary")
        self.summary_label.setFont(
            code_font()
        )
        self.summary_label.setTextFormat(Qt.TextFormat.PlainText)
        self.summary_label.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.summary_label.setMinimumWidth(0)
        protect_user_text(self.summary_label, "text", "toolTip")
        self.software_label = QLabel(self)
        self.software_label.setObjectName("moduleCommandSoftware")
        self.software_label.setProperty("role", "meta")
        self.software_label.setTextFormat(Qt.TextFormat.PlainText)
        self.software_label.setWordWrap(True)
        protect_user_text(self.software_label, "text")

        self.actions = QWidget(self)
        actions = QHBoxLayout(self.actions)
        actions.setContentsMargins(0, 0, 0, 0)
        actions.setSpacing(4)
        self.debug_button = QPushButton(self.actions)
        self.debug_button.setObjectName("moduleCommandDebug")
        set_button_role(self.debug_button, "secondary")
        self.debug_button.setAutoDefault(False)
        actions.addWidget(self.debug_button)
        self.up_button = QToolButton(self.actions)
        self.down_button = QToolButton(self.actions)
        self.remove_button = QToolButton(self.actions)
        for button in (
            self.up_button,
            self.down_button,
            self.remove_button,
        ):
            set_button_role(button, "quiet")
            button.setFixedSize(CONTROL_HEIGHT, CONTROL_HEIGHT)
            actions.addWidget(button)
        self.retranslate(index)

    # ---- values -----------------------------------------------------

    def values(self) -> tuple[str, str]:
        """Return this group's stripped command and chosen mode."""

        return self._code.strip(), self._interper

    @property
    def software(self) -> tuple[SoftwareVersion, ...]:
        return self._software

    def set_values(
        self, code: str, interper: str, software: tuple[SoftwareVersion, ...] = (),
    ) -> None:
        """Replace the command, mode and software (Apply in the debug window)."""

        if not isinstance(code, str):
            raise TypeError("command group code must be str")
        if interper not in ("direct", "shell"):
            raise ValueError(f"invalid command group interper: {interper!r}")
        self._code = code
        self._interper = interper
        self._software = unique_software(software)
        self._render_values()

    # ---- presentation -----------------------------------------------

    def _summary_text(self) -> str:
        script = parse_script(self._code)
        text = self._code if script is None else script.body
        lines = [line for line in text.strip().splitlines() if line.strip()]
        if script is None and not lines:
            return self.language.tr("cross.command_group_empty")
        # Of a script its program is shown: the first line is mostly an import.
        first = " ".join(lines[0].split()) if script is None else script.program
        if script is not None or len(lines) > 1:
            first += "  " + self.language.tr("cross.command_group_lines", count=len(lines))
        return first

    def _render_values(self) -> None:
        tr = self.language.tr
        script = parse_script(self._code)
        mode = "script" if script is not None else self._interper
        self.mode_label.setText(
            tr("cross.command_mode_script", language=LANGUAGE_NAMES[script.language])
            if script is not None else tr(f"cross.command_mode_{mode}")
        )
        self.mode_label.setToolTip(tr(f"cross.command_{mode}_hint"))
        empty = not self._code.strip()
        self.summary_label.setProperty("role", "secondary" if empty else None)
        self.summary_label.style().unpolish(self.summary_label)
        self.summary_label.style().polish(self.summary_label)
        self.summary_label.setToolTip(
            "" if empty else self._code.strip() if script is None
            else f"{script.program}\n\n{script.body}"
        )
        self.summary_label.setAccessibleName(
            tr("cross.command_group_editor", index=self._index)
        )
        self.software_label.setText(
            tr("software.overview", text=software_text(self.language, self._software))
            if self._software else ""
        )
        self.software_label.setVisible(bool(self._software))
        self._elide_summary()

    def _elide_summary(self) -> None:
        text = self._summary_text()
        width = max(0, self.summary_label.width())
        metrics = self.summary_label.fontMetrics()
        self.summary_label.setText(
            metrics.elidedText(text, Qt.TextElideMode.ElideRight, width) if width else text
        )

    def _reflow(self) -> None:
        """One line when there is room for a readable summary, else two."""

        fixed = (
            self.index_label.sizeHint().width()
            + self.mode_label.sizeHint().width()
            + self.actions.sizeHint().width()
            + 3 * CONTROL_SPACING
            + 20
        )
        stacked = self.width() - fixed < _MIN_SUMMARY_WIDTH
        if stacked == self._stacked:
            return
        self._stacked = stacked
        for widget in (
            self.index_label, self.mode_label, self.summary_label, self.actions,
            self.software_label,
        ):
            self.grid.removeWidget(widget)
        if stacked:
            self.grid.addWidget(self.index_label, 0, 0)
            self.grid.addWidget(self.mode_label, 0, 1)
            self.grid.addWidget(self.actions, 0, 2, Qt.AlignRight)
            self.grid.addWidget(self.summary_label, 1, 0, 1, 3)
            self.grid.addWidget(self.software_label, 2, 0, 1, 3)
            self.grid.setColumnStretch(1, 1)
            self.grid.setColumnStretch(2, 0)
        else:
            self.grid.addWidget(self.index_label, 0, 0)
            self.grid.addWidget(self.mode_label, 0, 1)
            self.grid.addWidget(self.summary_label, 0, 2)
            self.grid.addWidget(self.software_label, 1, 2)
            self.grid.addWidget(self.actions, 0, 3)
            self.grid.setColumnStretch(1, 0)
            self.grid.setColumnStretch(2, 1)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._reflow()
        self._elide_summary()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self._reflow()
        self._elide_summary()

    def mouseDoubleClickEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self.debug_button.click()
            return
        super().mouseDoubleClickEvent(event)

    def retranslate(self, index: int) -> None:
        tr = self.language.tr
        self._index = index
        self.index_label.setText(tr("cross.command_group", index=index))
        self.debug_button.setText(tr("cross.debug_command_group"))
        self.debug_button.setToolTip(tr("cross.debug_command_group_hint"))
        self.debug_button.setAccessibleName(
            tr("cross.debug_command_group_name", index=index)
        )
        for button, key, glyph in (
            (self.up_button, "cross.move_command_group_up", "↑"),
            (self.down_button, "cross.move_command_group_down", "↓"),
            (self.remove_button, "cross.remove_command_group", "×"),
        ):
            text = tr(key)
            button.setText(glyph)
            button.setFixedSize(max(CONTROL_HEIGHT, button.minimumSizeHint().width()), CONTROL_HEIGHT)
            button.setAccessibleName(f"{text} {index}")
            button.setToolTip(text)
        self._stacked = None
        self._render_values()
        self._reflow()


class ModuleCommandGroupsEditor(QWidget):
    """Edit an ordered list of (command, mode) groups for one module.

    Each group is one row (number, mode, first line of the command, then
    Debug / up / down / remove); the full command is edited in the debug
    window, which can also expand it for a list entry and run it. "Add
    command group" opens that window for a new group, added on Apply.
    Legacy MULTICMD text is split into groups by ``set_module`` (the prefix
    form stays whole); the core ``_normalized_module_payload`` normalizes
    0/1/N groups on save.

    With an apply saver (``set_apply_saver``) the debug window's button is
    "Apply and save module": the edits go to the rows, then the saver saves
    the form, and the window closes only when that saved.
    """

    groupsChanged = Signal()

    def __init__(
        self,
        language: LanguageController,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        if not isinstance(language, LanguageController):
            raise TypeError(
                "ModuleCommandGroupsEditor requires LanguageController"
            )
        self.language = language
        self.setObjectName("moduleCommandGroupsEditor")
        self.cards: list[_CommandGroupCard] = []
        self._debug_source_provider: Callable[[], CommandDebugSource | None] | None = None
        self.debug_executor_factory: Callable[[], object] = CodeExecutor
        # One debug window per editor (= per module); its tabs are the rows.
        self._debug_dialog: QtCommandDebugDialog | None = None
        # The open "remove this command group?" question (tests answer it).
        self.active_remove_confirmation: QMessageBox | None = None
        self._module_name: str | None = None
        # "Apply and save module" in the debug window: saves the form these rows
        # belong to; True only while that save runs (see close_debug_windows).
        self._apply_saver: Callable[[], Any] | None = None
        self._apply_saving = False
        self._software_library: SoftwareLibrary | None = None

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(CONTROL_SPACING)
        layout.setAlignment(Qt.AlignTop)
        self.cards_layout = QVBoxLayout()
        self.cards_layout.setSpacing(6)
        layout.addLayout(self.cards_layout)
        self.empty_label = QLabel(self)
        self.empty_label.setProperty("role", "secondary")
        self.empty_label.setWordWrap(True)
        layout.addWidget(self.empty_label)
        self.add_button = QPushButton(self)
        set_button_role(self.add_button, "secondary")
        self.add_button.clicked.connect(self.open_new_group_debug)
        install_field_help(self.add_button, "help.module.commands", language)
        layout.addWidget(self.add_button)

        self.language.languageChanged.connect(self.retranslate_ui)
        self.set_groups([("", default_command_mode())])
        self.retranslate_ui()

    # ---- public API -------------------------------------------------

    def set_debug_source_provider(
        self,
        provider: Callable[[], CommandDebugSource | None] | None,
    ) -> None:
        """Say where the debug window gets list entries and constants.

        ``provider`` is called each time a debug window opens. Without one
        (the cross-project template editor) the window can only check the
        command itself.
        """

        if provider is not None and not callable(provider):
            raise TypeError("debug source provider must be callable")
        self._debug_source_provider = provider

    def set_software_library(self, library: SoftwareLibrary | None) -> None:
        """Where the debug window's software versions are kept to choose from."""

        self._software_library = library

    def set_apply_saver(self, saver: Callable[[], Any] | None) -> None:
        """Say who saves the form after the debug window's "Apply and save module".

        ``saver`` is called without arguments once the edits are in the rows;
        it returns False (or raises) when the form was not saved, and the
        window then stays open. Without one the window ends with "Apply". A
        window that is already open keeps the button it was opened with.
        """

        if saver is not None and not callable(saver):
            raise TypeError("apply saver must be callable")
        self._apply_saver = saver

    def set_module(self, module: QCModule) -> None:
        """Present one module's commands as editable groups.

        Reloading the module already shown with the same commands (as after
        saving it) keeps the rows and their open debug windows.
        """

        if not isinstance(module, QCModule):
            raise TypeError("command editor requires QCModule")
        groups = _legacy_module_groups(module)
        software = module_command_software(module)
        same = (
            self.cards
            and module.name == self._module_name
            and tuple((code.strip(), mode) for code, mode in groups) == self.groups()
            and tuple(software) == self.group_software()
        )
        if same:
            return
        self.set_groups(groups, software)
        self._module_name = module.name

    def set_groups(self, groups, software=()) -> None:
        """Install ``[(code, interper), …]`` drafts and rebuild the rows.

        ``software`` has the versions of each group, in the same order.

        Open debug windows close and any edit not yet applied there is
        dropped, like the rest of an unsaved module form.
        """

        drafts: list[tuple[str, str]] = []
        for code, interper in groups:
            if not isinstance(code, str):
                raise TypeError("command group code must be str")
            if interper not in ("direct", "shell"):
                raise ValueError(
                    f"invalid command group interper: {interper!r}"
                )
            drafts.append((code, interper))
        # Validate the entire candidate before replacing any existing draft.
        self._module_name = None
        self.close_debug_windows()
        for card in self.cards:
            self.cards_layout.removeWidget(card)
            card.hide()
            card.deleteLater()
        self.cards = []
        for index, (code, mode) in enumerate(drafts):
            self._append_card(
                code, mode, software[index] if index < len(software) else ()
            )
        self._update_card_actions()

    def groups(self) -> tuple[tuple[str, str], ...]:
        """Return the current groups in order, blank commands included."""

        return tuple(card.values() for card in self.cards)

    def group_software(self) -> tuple[tuple[SoftwareVersion, ...], ...]:
        """The software versions of each group, in the order of ``groups()``."""

        return tuple(card.software for card in self.cards)

    def command_groups_payload(self) -> dict[str, CommandGroup]:
        """Return sequentially keyed groups with blank commands dropped."""

        return command_groups(self.groups(), self.group_software())

    @Slot()
    def add_group(
        self, code: str = "", interper: str | None = None,
        software: tuple[SoftwareVersion, ...] = (),
    ) -> _CommandGroupCard:
        """Append one group row directly (Apply of a new-group window)."""

        self._append_card(code, interper or default_command_mode(), software)
        self._update_card_actions()
        self.groupsChanged.emit()
        return self.cards[-1]

    def debug_window(self, card: _CommandGroupCard | None = None) -> QtCommandDebugDialog | None:
        """The open debug window (with a tab for ``card``, when given)."""

        dialog = self._debug_dialog
        if dialog is None or card is None:
            return dialog
        return dialog if id(card) in dict.fromkeys(key for key, _c, _m in dialog.group_values()) else None

    def open_debug(self, card: _CommandGroupCard) -> QtCommandDebugDialog:
        """Open (or raise) the module's debug window on one row's tab."""

        if self._card_index(card) is None:
            raise ValueError("command group row is not in this editor")
        dialog = self._ensure_debug_dialog()
        dialog.focus_group(id(card))
        dialog.raise_()
        dialog.activateWindow()
        return dialog

    @Slot()
    def open_new_group_debug(self) -> QtCommandDebugDialog:
        """Open the debug window on a "New group" tab; Apply adds the row."""

        dialog = self._ensure_debug_dialog()
        dialog.ensure_new_group()
        dialog.raise_()
        dialog.activateWindow()
        return dialog

    def close_debug_windows(self) -> None:
        """Close the debug window without asking (unapplied edits are dropped)."""

        dialog = self._debug_dialog
        if dialog is None:
            return
        if self._apply_saving:
            # The save of "Apply and save module" reloaded the rows. apply() ends
            # the window as accepted when it goes on; discarding it here would end
            # it twice, the first time as rejected.
            return
        self._debug_dialog = None
        dialog.discard()

    def has_unapplied_debug_edits(self) -> bool:
        """Whether the debug window has edits that the rows do not have yet."""

        return self._debug_dialog is not None and self._debug_dialog.is_dirty()

    def apply_debug_edits(self) -> None:
        """Take the edits of the debug window over into the rows."""

        if self.has_unapplied_debug_edits():
            self._apply_debug_groups(self._debug_dialog.group_values())
            self.close_debug_windows()

    # ---- internals --------------------------------------------------

    def _row_groups(self) -> list[tuple[int, str, str]]:
        return [(id(card), *card.values()) for card in self.cards]

    def _row_software(self) -> dict[int, tuple[SoftwareVersion, ...]]:
        return {id(card): card.software for card in self.cards}

    def _ensure_debug_dialog(self) -> QtCommandDebugDialog:
        if self._debug_dialog is not None:
            return self._debug_dialog
        source = (
            self._debug_source_provider()
            if self._debug_source_provider is not None
            else None
        )
        dialog = QtCommandDebugDialog(
            self.language,
            groups=self._row_groups(),
            software=self._row_software(),
            software_library=self._software_library,
            source=source,
            runner=DraftRunner(self.debug_executor_factory),
            apply_save=(
                self._save_after_apply if self._apply_saver is not None else None
            ),
            parent=self.window(),
        )
        dialog.applied.connect(self._apply_debug_groups)
        dialog.finished.connect(self._forget_debug_dialog)
        self._debug_dialog = dialog
        dialog.show()
        return dialog

    def _save_after_apply(self) -> bool:
        """The form save of "Apply and save module"; False keeps the window open."""

        self._apply_saving = True
        try:
            return self._apply_saver() is not False
        finally:
            self._apply_saving = False

    @Slot(object)
    def _apply_debug_groups(self, groups) -> None:
        cards = {id(card): card for card in self.cards}
        dialog = self._debug_dialog
        software = dialog.group_software() if dialog is not None else {}
        focus = None
        for key, code, mode in groups:
            if key == NEW_GROUP:
                if code.strip():
                    focus = self.add_group(code, mode, software.get(key, ()))
                continue
            card = cards.get(key)
            if card is not None:
                card.set_values(code, mode, software.get(key, card.software))
                focus = focus or card
        self.groupsChanged.emit()
        if focus is not None:
            focus.debug_button.setFocus()

    @Slot()
    def _forget_debug_dialog(self, *_args) -> None:
        self._debug_dialog = None

    def _sync_debug_dialog(self) -> None:
        if self._debug_dialog is not None:
            self._debug_dialog.sync_groups(self._row_groups(), self._row_software())

    def _append_card(
        self, code: str, interper: str, software: tuple[SoftwareVersion, ...] = (),
    ) -> None:
        card = _CommandGroupCard(
            self.language, len(self.cards) + 1, code, interper, self, software
        )
        card.debug_button.clicked.connect(lambda: self.open_debug(card))
        card.up_button.clicked.connect(lambda: self._move_card(card, -1))
        card.down_button.clicked.connect(lambda: self._move_card(card, 1))
        card.remove_button.clicked.connect(lambda: self._remove_card(card))
        self.cards_layout.addWidget(card)
        self.cards.append(card)

    def _card_index(self, card: _CommandGroupCard) -> int | None:
        for position, item in enumerate(self.cards):
            if item is card:
                return position
        return None

    def _move_card(self, card: _CommandGroupCard, delta: int) -> None:
        index = self._card_index(card)
        if index is None:
            return
        target = index + delta
        if target < 0 or target >= len(self.cards):
            return
        self.cards.insert(target, self.cards.pop(index))
        self.cards_layout.removeWidget(card)
        self.cards_layout.insertWidget(target, card)
        self._update_card_actions()
        self.groupsChanged.emit()
        button = card.up_button if delta < 0 else card.down_button
        (button if button.isEnabled() else card.debug_button).setFocus()

    def _remove_card(self, card: _CommandGroupCard) -> None:
        index = self._card_index(card)
        if index is None:
            return
        if not self._confirm_remove(card, index + 1):
            return
        # The rows may have been rebuilt while the question was up.
        index = self._card_index(card)
        if index is None:
            return
        self.cards.pop(index)
        self.cards_layout.removeWidget(card)
        card.hide()
        card.deleteLater()
        self._update_card_actions()
        self.groupsChanged.emit()
        if self.cards:
            self.cards[min(index, len(self.cards) - 1)].debug_button.setFocus()
        else:
            self.add_button.setFocus()

    def _confirm_remove(self, card: _CommandGroupCard, number: int) -> bool:
        """Ask before removing a group that has a command (an empty one goes)."""

        code, _mode = card.values()
        dialog = self._debug_dialog
        unapplied = dialog is not None and dialog.has_unapplied_changes(id(card))
        if not code.strip() and not unapplied:
            return True
        tr = self.language.tr
        script = parse_script(code)
        lines = [script.program, ""] if script is not None else code.strip().splitlines() or [""]
        shown = lines[0] if len(lines) == 1 else f"{lines[0]} …"
        text = tr("cross.remove_command_group_confirm", index=number, command=shown)
        if unapplied:
            text += "\n\n" + tr("cross.remove_command_group_unapplied")
        box = QMessageBox(
            QMessageBox.Question,
            tr("cross.remove_command_group_title", index=number),
            text,
            QMessageBox.Yes | QMessageBox.No,
            self,
        )
        box.setDefaultButton(QMessageBox.No)
        box.button(QMessageBox.Yes).setText(tr("cross.remove_command_group"))
        box.button(QMessageBox.No).setText(tr("cross.remove_command_group_keep"))
        self.active_remove_confirmation = box
        try:
            return box.exec() == QMessageBox.Yes
        finally:
            self.active_remove_confirmation = None
            box.deleteLater()

    def _update_card_actions(self) -> None:
        self.empty_label.setVisible(not self.cards)
        for position, card in enumerate(self.cards):
            card.retranslate(position + 1)
            card.up_button.setEnabled(position > 0)
            card.down_button.setEnabled(position < len(self.cards) - 1)
        self._sync_debug_dialog()

    @Slot()
    def retranslate_ui(self) -> None:
        tr = self.language.tr
        self.add_button.setText(tr("cross.add_command_group"))
        self.add_button.setToolTip(tr("cross.add_command_group_hint"))
        self.empty_label.setText(tr("cross.no_command_groups"))
        for index, card in enumerate(self.cards, start=1):
            card.retranslate(index)


def _legacy_module_groups(module: QCModule) -> list[tuple[str, str]]:
    """Split one module into editor groups (new format wins, else MULTICMD)."""

    if module.commands:
        return [
            (group.code, group.interper)
            for group in ordered_command_groups(module.commands)
        ]
    code = module.code or ""
    if not code.strip():
        return [("", default_command_mode())]
    parts = split_multicmd_template(code)
    if parts is None or parts[0].strip():
        # 普通文本、SCRIPT 或带前缀的 MULTICMD（前缀必须 Shell，不拆）
        return [(code, module.interper)]
    segments = split_multicmd_segments(parts[1])
    if not segments or any(split_multicmd_template(segment) is not None for segment in segments):
        # Re-rendering a split segment must not reinterpret a literal MULTICMD
        # inside a path/argument as a new template. Keep this legacy form whole.
        return [(code, module.interper)]
    return [(segment, module.interper) for segment in segments]


def module_command_groups(module: QCModule) -> list[tuple[str, str]]:
    """A module's commands as ``[(code, mode), …]``, as the editor shows them."""

    return _legacy_module_groups(module)


def module_command_software(module: QCModule) -> list[tuple[SoftwareVersion, ...]]:
    """The software versions of each group of ``module_command_groups``."""

    if module.commands:
        return [group.software for group in ordered_command_groups(module.commands)]
    # One stored command; an old MULTICMD text may show as several groups.
    return [module.software for _group in _legacy_module_groups(module)]


def command_groups(groups, software=()) -> dict[str, CommandGroup]:
    """Editor groups as the module stores them: numbered, blank ones dropped."""

    kept = [
        (code, mode, software[index] if index < len(software) else ())
        for index, (code, mode) in enumerate(groups)
        if code.strip()
    ]
    return {
        str(index): CommandGroup(str(index), code, mode, tuple(chosen))
        for index, (code, mode, chosen) in enumerate(kept, start=1)
    }


__all__ = [
    "command_groups",
    "module_command_software",
    "CommandDebugSource",
    "module_command_groups",
    "ModuleCommandGroupsEditor",
    "confirm_command_group_syntax",
]
