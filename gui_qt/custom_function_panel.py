"""Settings › 函数库: one card per formula function.

Built-in functions show their fixed name, signature and description; only a
personal note can be written. Custom functions are written in Python: the card
holds the name, the note, the code and the calculation mode. All functions are
shared by every project on this computer.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

import pandas as pd
from PySide6.QtCore import QRegularExpression, Qt, Signal, Slot
from PySide6.QtGui import QFontDatabase, QRegularExpressionValidator
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMenu,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from core.custom_functions import (
    CUSTOM_FUNCTION_CATEGORY,
    CustomFunctionError,
    compile_custom_function,
    outline_custom_function,
)
from core.template_service import TemplateService
from gui_qt.i18n import LanguageController, protect_user_text
from gui_qt.theme import CONTROL_SPACING, set_button_role, set_label_tone
from models.formula_function import FORMULA_FUNCTION_CATALOG, FormulaFunctionSpec


CATEGORY_ORDER = ("custom", "text", "numeric", "aggregate", "path", "control")
_DEF_NAME = re.compile(r"^(\s*def\s+)([A-Za-z_][A-Za-z0-9_]*)(\s*\()", re.M)

# Starting points offered by "新建函数 ▾": (key, mode, name, zh note, en note, zh code, en code)
_STARTERS = {
    "blank_row": (
        "row",
        "MYFUNC",
        "",
        "",
        "def MYFUNC(text):\n    return text.strip().upper()\n",
        "def MYFUNC(text):\n    return text.strip().upper()\n",
    ),
    "blank_column": (
        "column",
        "MYFUNC",
        "",
        "",
        "def MYFUNC(value):\n    return value.rank()\n",
        "def MYFUNC(value):\n    return value.rank()\n",
    ),
    "tonumber": (
        "row",
        "TONUMBER",
        '把带单位的文本转成数字，例如 TONUMBER("0.35mm") → 0.35',
        'Turn text with units into a number, e.g. TONUMBER("0.35mm") → 0.35',
        'def TONUMBER(text):\n    m = re.search(r"-?\\d+(\\.\\d+)?", text)\n'
        '    if m is None:\n        raise ValueError("没有数字")\n'
        "    return float(m.group())\n",
        'def TONUMBER(text):\n    m = re.search(r"-?\\d+(\\.\\d+)?", text)\n'
        '    if m is None:\n        raise ValueError("no number")\n'
        "    return float(m.group())\n",
    ),
    "contains_any": (
        "row",
        "CONTAINS_ANY",
        '是否包含任意一个词，词之间用 | 分隔，例如 CONTAINS_ANY([notes], "运动|伪影")',
        'Whether the text contains any of the words separated by |, e.g. CONTAINS_ANY([notes], "motion|artifact")',
        'def CONTAINS_ANY(text, words):\n    return any(w and w in text for w in words.split("|"))\n',
        'def CONTAINS_ANY(text, words):\n    return any(w and w in text for w in words.split("|"))\n',
    ),
    "zscore_by": (
        "column",
        "ZSCORE_BY",
        "组内 z 分数（整列计算），例如 ZSCORE_BY([fd_mean], [site])",
        "Z-score within each group (whole column), e.g. ZSCORE_BY([fd_mean], [site])",
        'def ZSCORE_BY(value, group):\n    g = value.groupby(group)\n'
        '    return (value - g.transform("mean")) / g.transform("std")\n',
        'def ZSCORE_BY(value, group):\n    g = value.groupby(group)\n'
        '    return (value - g.transform("mean")) / g.transform("std")\n',
    ),
}
STARTER_KEYS = tuple(_STARTERS)


class FunctionCard(QFrame):
    """One collapsed/expanded card in the function library."""

    editRequested = Signal(object)

    def __init__(self, key: tuple[str, str], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.key = key
        self.setObjectName("functionCard")
        self.setProperty("surface", "true")
        self.setProperty("expanded", "false")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 8, 10, 10)
        layout.setSpacing(2)
        header = QHBoxLayout()
        header.setSpacing(8)
        self.name_label = QLabel(self)
        self.name_label.setObjectName("functionCardName")
        self.name_label.setProperty("role", "sectionTitle")
        protect_user_text(self.name_label, "text")
        self.kind_badge = QLabel(self)
        self.kind_badge.setProperty("role", "pill")
        self.mode_badge = QLabel(self)
        self.mode_badge.setProperty("role", "pill")
        self.warning_badge = QLabel(self)
        self.warning_badge.setProperty("role", "pill")
        self.warning_badge.setProperty("tone", "warning")
        self.signature_label = QLabel(self)
        self.signature_label.setObjectName("functionCardSignature")
        self.signature_label.setProperty("role", "secondary")
        protect_user_text(self.signature_label, "text")
        self.edit_button = QPushButton(self)
        self.edit_button.setObjectName("functionCardEdit")
        set_button_role(self.edit_button, "quiet")
        center = Qt.AlignmentFlag.AlignVCenter
        header.addWidget(self.name_label, 0, center)
        header.addWidget(self.kind_badge, 0, center)
        header.addWidget(self.mode_badge, 0, center)
        header.addWidget(self.warning_badge, 0, center)
        header.addWidget(self.signature_label, 1, center)
        header.addWidget(self.edit_button, 0, center)
        layout.addLayout(header)
        self.summary_label = QLabel(self)
        self.summary_label.setObjectName("functionCardSummary")
        self.summary_label.setProperty("role", "secondary")
        self.summary_label.setWordWrap(True)
        self.summary_label.setTextFormat(Qt.TextFormat.PlainText)
        protect_user_text(self.summary_label, "text")
        layout.addWidget(self.summary_label)
        self.body = QVBoxLayout()
        self.body.setContentsMargins(0, 4, 0, 0)
        layout.addLayout(self.body)
        self.edit_button.clicked.connect(lambda: self.editRequested.emit(self))

    def mousePressEvent(self, event) -> None:  # noqa: N802 - Qt API
        if self.property("expanded") != "true":
            self.editRequested.emit(self)
        super().mousePressEvent(event)

    def set_expanded(self, expanded: bool) -> None:
        value = "true" if expanded else "false"
        if self.property("expanded") != value:
            self.setProperty("expanded", value)
            self.style().unpolish(self)
            self.style().polish(self)


class CustomFunctionPanel(QWidget):
    """Searchable cards for built-in and custom formula functions."""

    functionsChanged = Signal()

    def __init__(
        self,
        templates: TemplateService,
        language: LanguageController,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.templates = templates
        self.language = language
        self.cards: dict[tuple[str, str], FunctionCard] = {}
        self.expanded_key: tuple[str, str] | None = None
        self._entries: dict[str, object] = {}
        self._notes: dict[str, str] = {}
        self._failures: dict[str, str] = {}
        self._new_draft: tuple[str, str, str, str] | None = None  # mode, name, note, code
        self._synced_name = ""
        self._section_labels: dict[str, QLabel] = {}
        self.setObjectName("customFunctionPanel")
        self._build_ui()
        self.language.languageChanged.connect(self.retranslate_ui)
        self.refresh()
        self.retranslate_ui()

    # ---- construction -------------------------------------------------

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(CONTROL_SPACING)
        self.intro_label = QLabel(self)
        self.intro_label.setObjectName("customFunctionIntro")
        self.intro_label.setProperty("role", "secondary")
        self.intro_label.setWordWrap(True)
        layout.addWidget(self.intro_label)

        toolbar = QHBoxLayout()
        toolbar.setSpacing(CONTROL_SPACING)
        self.search_edit = QLineEdit(self)
        self.search_edit.setObjectName("functionSearch")
        self.search_edit.setClearButtonEnabled(True)
        self.search_edit.setMinimumWidth(80)
        self.category_combo = QComboBox(self)
        self.category_combo.setObjectName("functionCategory")
        self.new_button = QPushButton(self)
        self.new_button.setObjectName("newCustomFunctionButton")
        set_button_role(self.new_button, "primary")
        self.new_menu = QMenu(self.new_button)
        self.new_button.setMenu(self.new_menu)
        self.more_button = QPushButton(self)
        self.more_button.setObjectName("functionMoreButton")
        self.more_menu = QMenu(self.more_button)
        self.import_action = self.more_menu.addAction("")
        self.export_action = self.more_menu.addAction("")
        self.more_button.setMenu(self.more_menu)
        toolbar.addWidget(self.search_edit, 1)
        toolbar.addWidget(self.category_combo)
        toolbar.addWidget(self.new_button)
        toolbar.addWidget(self.more_button)
        layout.addLayout(toolbar)

        self.notice_label = QLabel(self)
        self.notice_label.setObjectName("functionNotice")
        self.notice_label.setProperty("role", "secondary")
        self.notice_label.setWordWrap(True)
        self.notice_label.hide()
        layout.addWidget(self.notice_label)

        self.scroll = QScrollArea(self)
        self.scroll.setObjectName("functionScroll")
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.content = QWidget(self.scroll)
        self.content.setObjectName("functionCards")
        self.cards_layout = QVBoxLayout(self.content)
        self.cards_layout.setContentsMargins(0, 0, 4, 0)
        self.cards_layout.setSpacing(8)
        self.scroll.setWidget(self.content)
        layout.addWidget(self.scroll, 1)
        self.no_match_label = QLabel(self.content)
        self.no_match_label.setObjectName("functionNoMatch")
        self.no_match_label.setProperty("role", "secondary")
        self.no_match_label.setAlignment(Qt.AlignCenter)

        self._build_builtin_editor()
        self._build_custom_editor()

        self.search_edit.textChanged.connect(self._apply_search)
        self.category_combo.currentIndexChanged.connect(self._apply_search)
        self.import_action.triggered.connect(self._choose_import)
        self.export_action.triggered.connect(self._choose_export)

    def _build_builtin_editor(self) -> None:
        editor = QWidget(self)
        editor.setObjectName("builtinFunctionEditor")
        layout = QVBoxLayout(editor)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(CONTROL_SPACING)
        self.builtin_example = QLabel(editor)
        self.builtin_example.setObjectName("builtinFunctionExample")
        self.builtin_example.setProperty("role", "secondary")
        self.builtin_example.setWordWrap(True)
        self.builtin_example.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.builtin_locked = QLabel(editor)
        self.builtin_locked.setProperty("role", "tertiary")
        self.builtin_locked.setWordWrap(True)
        self.builtin_note_label = QLabel(editor)
        self.builtin_note_edit = QPlainTextEdit(editor)
        self.builtin_note_edit.setObjectName("builtinFunctionNote")
        self.builtin_note_edit.setTabChangesFocus(True)
        self.builtin_note_edit.setFixedHeight(64)
        buttons = QHBoxLayout()
        self.clear_note_button = QPushButton(editor)
        set_button_role(self.clear_note_button, "quiet")
        self.builtin_cancel_button = QPushButton(editor)
        self.save_note_button = QPushButton(editor)
        self.save_note_button.setObjectName("saveBuiltinNoteButton")
        set_button_role(self.save_note_button, "primary")
        buttons.addWidget(self.clear_note_button)
        buttons.addStretch(1)
        buttons.addWidget(self.builtin_cancel_button)
        buttons.addWidget(self.save_note_button)
        layout.addWidget(self.builtin_example)
        layout.addWidget(self.builtin_note_label)
        layout.addWidget(self.builtin_note_edit)
        layout.addWidget(self.builtin_locked)
        layout.addLayout(buttons)
        editor.hide()
        self.builtin_editor = editor
        self.save_note_button.clicked.connect(self.save_note)
        self.clear_note_button.clicked.connect(self.clear_note)
        self.builtin_cancel_button.clicked.connect(self.collapse)

    def _build_custom_editor(self) -> None:
        editor = QWidget(self)
        editor.setObjectName("customFunctionEditor")
        layout = QVBoxLayout(editor)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(CONTROL_SPACING)
        name_row = QHBoxLayout()
        self.name_label = QLabel(editor)
        self.name_edit = QLineEdit(editor)
        self.name_edit.setObjectName("customFunctionName")
        self.name_edit.setValidator(
            QRegularExpressionValidator(QRegularExpression("[A-Za-z][A-Za-z0-9_]{0,39}"), self.name_edit)
        )
        self.column_check = QCheckBox(editor)
        self.column_check.setObjectName("customFunctionColumnMode")
        name_row.addWidget(self.name_label)
        name_row.addWidget(self.name_edit, 1)
        name_row.addWidget(self.column_check)
        layout.addLayout(name_row)
        self.note_label = QLabel(editor)
        self.note_edit = QPlainTextEdit(editor)
        self.note_edit.setObjectName("customFunctionNote")
        self.note_edit.setTabChangesFocus(True)
        self.note_edit.setFixedHeight(56)
        layout.addWidget(self.note_label)
        layout.addWidget(self.note_edit)
        self.code_label = QLabel(editor)
        mono = QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont)
        self.code_edit = QPlainTextEdit(editor)
        self.code_edit.setObjectName("customFunctionCode")
        self.code_edit.setFont(mono)
        self.code_edit.setLineWrapMode(QPlainTextEdit.NoWrap)
        self.code_edit.setTabStopDistance(
            self.code_edit.fontMetrics().horizontalAdvance(" ") * 4
        )
        self.code_edit.setMinimumHeight(140)
        layout.addWidget(self.code_label)
        layout.addWidget(self.code_edit)
        self.status_label = QLabel(editor)
        self.status_label.setObjectName("customFunctionStatus")
        self.status_label.setProperty("role", "secondary")
        self.status_label.setWordWrap(True)
        layout.addWidget(self.status_label)
        trial_row = QHBoxLayout()
        self.trial_label = QLabel(editor)
        self.trial_edit = QLineEdit(editor)
        self.trial_edit.setObjectName("customFunctionTrialArgs")
        self.trial_button = QPushButton(editor)
        self.trial_button.setObjectName("customFunctionTrialButton")
        trial_row.addWidget(self.trial_label)
        trial_row.addWidget(self.trial_edit, 1)
        trial_row.addWidget(self.trial_button)
        layout.addLayout(trial_row)
        self.trial_result = QLabel(editor)
        self.trial_result.setObjectName("customFunctionTrialResult")
        self.trial_result.setFont(mono)
        self.trial_result.setWordWrap(True)
        self.trial_result.setTextInteractionFlags(Qt.TextSelectableByMouse)
        protect_user_text(self.trial_result, "text")
        layout.addWidget(self.trial_result)
        self.error_label = QLabel(editor)
        self.error_label.setObjectName("customFunctionError")
        self.error_label.setProperty("role", "error")
        self.error_label.setWordWrap(True)
        self.error_label.hide()
        layout.addWidget(self.error_label)
        buttons = QHBoxLayout()
        self.delete_button = QPushButton(editor)
        self.delete_button.setObjectName("deleteCustomFunctionButton")
        set_button_role(self.delete_button, "danger")
        self.cancel_button = QPushButton(editor)
        self.save_button = QPushButton(editor)
        self.save_button.setObjectName("saveCustomFunctionButton")
        set_button_role(self.save_button, "primary")
        buttons.addWidget(self.delete_button)
        buttons.addStretch(1)
        buttons.addWidget(self.cancel_button)
        buttons.addWidget(self.save_button)
        layout.addLayout(buttons)
        editor.hide()
        self.custom_editor = editor

        self.name_edit.textEdited.connect(self._name_edited)
        self.name_edit.textChanged.connect(self._update_status)
        self.code_edit.textChanged.connect(self._code_changed)
        self.column_check.toggled.connect(self._update_status)
        self.trial_button.clicked.connect(self.run_trial)
        self.trial_edit.returnPressed.connect(self.run_trial)
        self.save_button.clicked.connect(self.save_current)
        self.cancel_button.clicked.connect(self.collapse)
        self.delete_button.clicked.connect(self._confirm_delete)

    # ---- data ---------------------------------------------------------

    def refresh(self, preferred: tuple[str, str] | str | None = None) -> None:
        """Reload the library from disk and rebuild the cards.

        ``preferred`` opens one card afterwards: a card key, or a function name.
        """

        keep = preferred or self.expanded_key
        # Re-reading the library (e.g. reopening Settings) keeps unsaved edits
        # of the card that stays open.
        unsaved = (
            self._editor_state()
            if keep == self.expanded_key and self.has_unsaved_changes()
            else None
        )
        self._failures = {}
        try:
            entries = self.templates.custom_function_entries()
            _functions, self._failures = self.templates.load_custom_functions()
            self._notes = self.templates.builtin_function_notes()
            self._set_notice("")
        except Exception as exc:  # corrupt library file
            entries = ()
            self._notes = {}
            self._set_notice(str(exc), error=True)
        self._entries = {entry.name: entry for entry in entries}
        if isinstance(keep, str):
            keep = ("custom", keep) if keep in self._entries else ("builtin", keep.upper())
        self._rebuild_cards()
        if keep is not None and (keep in self.cards):
            self.expand(keep)
            if unsaved is not None:
                self._restore_editor_state(unsaved)
        else:
            self.expanded_key = None
        self._apply_search()

    def _detach_editors(self) -> None:
        for editor in (self.builtin_editor, self.custom_editor):
            editor.hide()
            editor.setParent(self)

    def _rebuild_cards(self) -> None:
        self._detach_editors()
        while self.cards_layout.count():
            item = self.cards_layout.takeAt(0)
            widget = item.widget()
            if widget is not None and widget is not self.no_match_label:
                widget.hide()
                widget.deleteLater()
        self.cards = {}
        self._section_labels = {}
        groups: dict[str, list[tuple[tuple[str, str], object]]] = {key: [] for key in CATEGORY_ORDER}
        if self._new_draft is not None:
            groups["custom"].append((("new", ""), None))
        for name, entry in self._entries.items():
            groups["custom"].append((("custom", name), entry))
        for spec in FORMULA_FUNCTION_CATALOG:
            groups.setdefault(spec.category, []).append((("builtin", spec.name), spec))
        for category in CATEGORY_ORDER:
            items = groups.get(category, [])
            header = QLabel(self.content)
            header.setObjectName(f"functionSection_{category}")
            header.setProperty("role", "tertiary")
            header.setProperty("category", category)
            self._section_labels[category] = header
            self.cards_layout.addWidget(header)
            for key, payload in items:
                card = FunctionCard(key, self.content)
                card.editRequested.connect(lambda current: self._toggle(current.key))
                self.cards[key] = card
                self._fill_card(card, payload)
                self.cards_layout.addWidget(card)
        self.cards_layout.addWidget(self.no_match_label)
        self.cards_layout.addStretch(1)

    def _fill_card(self, card: FunctionCard, payload) -> None:
        tr = self.language.tr
        kind, name = card.key
        if kind == "builtin":
            spec: FormulaFunctionSpec = payload
            card.name_label.setText(spec.name)
            card.kind_badge.setText(tr("func.badge_builtin"))
            set_label_tone(card.kind_badge, "pill", None)
            card.mode_badge.hide()
            card.warning_badge.hide()
            card.signature_label.setText(spec.signature)
            description = spec.description_en if self.language.language == "en" else spec.description_zh
            note = self._notes.get(spec.name, "")
            card.summary_label.setText(
                description + (("\n" + tr("func.note_prefix", note=note)) if note else "")
            )
            card.summary_label.show()
            card.search_text = " ".join(
                (spec.name, spec.signature, spec.description_zh, spec.description_en, note)
            ).casefold()
            card.category = spec.category
        else:
            if kind == "new":
                mode, draft_name, note, code = self._new_draft  # type: ignore[misc]
                source = code
                failure = ""
                card.name_label.setText(draft_name or tr("func.new_title"))
            else:
                entry = payload
                mode, note, source = entry.mode, entry.note, entry.source
                failure = self._failures.get(name, "")
                card.name_label.setText(name)
            card.kind_badge.setText(tr("func.badge_new") if kind == "new" else tr("func.badge_custom"))
            set_label_tone(card.kind_badge, "pill", "warning" if kind == "new" else "accent")
            card.mode_badge.setText(tr("func.badge_column") if mode == "column" else tr("func.badge_row"))
            card.mode_badge.show()
            card.warning_badge.setText(tr("func.badge_failed"))
            card.warning_badge.setVisible(bool(failure))
            try:
                outline = outline_custom_function(source)
                signature, docstring = outline.signature, outline.description
            except CustomFunctionError:
                signature, docstring = "", ""
            card.signature_label.setText(signature)
            summary = failure or note or docstring
            card.summary_label.setText(summary)
            card.summary_label.setVisible(bool(summary))
            card.search_text = " ".join((name, signature, note, docstring)).casefold()
            card.category = CUSTOM_FUNCTION_CATEGORY
        card.edit_button.setText(tr("func.edit"))

    def _payload(self, key: tuple[str, str]):
        kind, name = key
        if kind == "builtin":
            return next(item for item in FORMULA_FUNCTION_CATALOG if item.name == name)
        if kind == "custom":
            return self._entries.get(name)
        return None

    # ---- expanding ----------------------------------------------------

    def _toggle(self, key: tuple[str, str]) -> None:
        collapsing = self.expanded_key == key
        if not self.confirm_leave():
            return
        if collapsing:
            self.collapse()
        elif key in self.cards:
            self.expand(key)

    # ---- unsaved edits ----------------------------------------------------

    def _editor_state(self) -> tuple[str, ...] | None:
        """What the open editor shows now (None when no card is open)."""

        key = self.expanded_key
        if key is None:
            return None
        if key[0] == "builtin":
            return ("builtin", self.builtin_note_edit.toPlainText().strip())
        return (
            self._mode(),
            self.name_edit.text().strip(),
            self.note_edit.toPlainText().strip(),
            self.code_edit.toPlainText().replace("\r\n", "\n").strip("\n"),
        )

    def _stored_state(self) -> tuple[str, ...] | None:
        """What the open card holds on disk (or, for a new card, its start)."""

        key = self.expanded_key
        if key is None:
            return None
        kind, name = key
        if kind == "builtin":
            return ("builtin", self._notes.get(name, "").strip())
        if kind == "new":
            if self._new_draft is None:
                return None
            mode, draft_name, note, code = self._new_draft
        else:
            entry = self._entries.get(name)
            if entry is None:
                return None
            mode, draft_name, note, code = entry.mode, entry.name, entry.note, entry.source
        return (mode, draft_name.strip(), note.strip(), code.replace("\r\n", "\n").strip("\n"))

    def has_unsaved_changes(self) -> bool:
        """True when the open card was edited and not saved."""

        current = self._editor_state()
        return current is not None and current != self._stored_state()

    def _ask_unsaved(self) -> str:
        """Ask what to do with unsaved edits: "save", "discard" or "cancel"."""

        tr = self.language.tr
        key = self.expanded_key
        name = self.name_edit.text().strip() if key and key[0] != "builtin" else (key[1] if key else "")
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Question)
        box.setWindowTitle(tr("func.unsaved_title"))
        box.setText(tr("func.unsaved_text", name=name or "—"))
        box.setStandardButtons(
            QMessageBox.StandardButton.Save
            | QMessageBox.StandardButton.Discard
            | QMessageBox.StandardButton.Cancel
        )
        box.setDefaultButton(QMessageBox.StandardButton.Save)
        for button, text in (
            (QMessageBox.StandardButton.Save, "func.unsaved_save"),
            (QMessageBox.StandardButton.Discard, "func.unsaved_discard"),
            (QMessageBox.StandardButton.Cancel, "func.unsaved_keep"),
        ):
            box.button(button).setText(tr(text))
        answer = box.exec()
        if answer == QMessageBox.StandardButton.Save:
            return "save"
        if answer == QMessageBox.StandardButton.Discard:
            return "discard"
        return "cancel"

    def confirm_leave(self) -> bool:
        """Before the open card is left: save or discard its edits, or stay.

        Returns True when the caller may go on (nothing unsaved, saved, or
        discarded) and False when the person chose to keep editing or the save
        failed (its error is shown on the card).
        """

        if not self.has_unsaved_changes():
            return True
        choice = self._ask_unsaved()
        if choice == "cancel":
            return False
        if choice == "discard":
            if self.expanded_key is not None and self.expanded_key[0] == "new":
                self.collapse()
            return True
        key = self.expanded_key
        if key is not None and key[0] == "builtin":
            return self.save_note()
        return self.save_current()

    def _restore_editor_state(self, state: tuple[str, ...]) -> None:
        if self.expanded_key is None:
            return
        if self.expanded_key[0] == "builtin":
            self.builtin_note_edit.setPlainText(state[1])
            return
        mode, name, note, code = state
        self.column_check.blockSignals(True)
        self.column_check.setChecked(mode == "column")
        self.column_check.blockSignals(False)
        self.code_edit.blockSignals(True)
        self.code_edit.setPlainText(code)
        self.code_edit.blockSignals(False)
        self.name_edit.setText(name)
        self._synced_name = name
        self.note_edit.setPlainText(note)
        self._update_status()

    def expand(self, key: tuple[str, str]) -> None:
        """Open one card for editing (and close any other)."""

        card = self.cards.get(key)
        if card is None:
            raise KeyError(key)
        if self.expanded_key is not None and self.expanded_key in self.cards:
            previous = self.cards[self.expanded_key]
            previous.set_expanded(False)
            self._fill_card(previous, self._payload(self.expanded_key))
        self._detach_editors()
        self.expanded_key = key
        kind, name = key
        tr = self.language.tr
        if kind == "builtin":
            spec = next(item for item in FORMULA_FUNCTION_CATALOG if item.name == name)
            self.builtin_example.setText(tr("func.example_line", example=spec.example))
            self.builtin_note_edit.setPlainText(self._notes.get(name, ""))
            card.summary_label.setText(
                spec.description_en if self.language.language == "en" else spec.description_zh
            )
            card.body.addWidget(self.builtin_editor)
            self.builtin_editor.show()
        else:
            if kind == "new":
                mode, draft_name, note, code = self._new_draft  # type: ignore[misc]
            else:
                entry = self._entries[name]
                mode, draft_name, note, code = entry.mode, entry.name, entry.note, entry.source
            self.column_check.blockSignals(True)
            self.column_check.setChecked(mode == "column")
            self.column_check.blockSignals(False)
            self.name_edit.setText(draft_name)
            self._synced_name = draft_name
            self.note_edit.setPlainText(note)
            self.code_edit.blockSignals(True)
            self.code_edit.setPlainText(code)
            self.code_edit.blockSignals(False)
            self.trial_edit.clear()
            self._show_trial("", error=False)
            self._set_error(self._failures.get(name, "") if kind == "custom" else "")
            self.delete_button.setVisible(kind == "custom")
            card.summary_label.hide()
            card.body.addWidget(self.custom_editor)
            self.custom_editor.show()
            self._update_status()
        card.set_expanded(True)
        card.edit_button.setText(tr("func.collapse"))
        self.retranslate_editors()
        self.scroll.ensureWidgetVisible(card, 0, 40)

    @Slot()
    def collapse(self) -> None:
        key = self.expanded_key
        if key is None:
            return
        if key[0] == "new":
            self._new_draft = None
            self.expanded_key = None
            self.refresh()
            return
        card = self.cards.get(key)
        self._detach_editors()
        self.expanded_key = None
        if card is not None:
            card.set_expanded(False)
            self._fill_card(card, self._payload(key))

    def new_function(self, starter: str = "blank_row") -> None:
        """Add an unsaved custom card filled from one starting point."""

        if not self.confirm_leave():
            return
        mode, name, note_zh, note_en, code_zh, code_en = _STARTERS[starter]
        english = self.language.language == "en"
        self._new_draft = (mode, name, note_en if english else note_zh, code_en if english else code_zh)
        self.search_edit.clear()
        self.category_combo.setCurrentIndex(0)
        self.expanded_key = None
        self.refresh(("new", ""))
        self.name_edit.setFocus()

    # ---- custom editing -----------------------------------------------

    @Slot(str)
    def _name_edited(self, text: str) -> None:
        upper = text.upper()
        if upper != text:
            position = self.name_edit.cursorPosition()
            self.name_edit.setText(upper)
            self.name_edit.setCursorPosition(position)
        code = self.code_edit.toPlainText()
        match = _DEF_NAME.search(code)
        if match is not None and match.group(2) == self._synced_name and upper:
            self.code_edit.blockSignals(True)
            self.code_edit.setPlainText(
                code[: match.start(2)] + upper + code[match.end(2):]
            )
            self.code_edit.blockSignals(False)
            self._synced_name = upper
        self._update_status()

    @Slot()
    def _code_changed(self) -> None:
        try:
            outline = outline_custom_function(self.code_edit.toPlainText())
        except CustomFunctionError:
            outline = None
        if (
            outline is not None
            and outline.name != self.name_edit.text()
            and self.name_edit.text() in (self._synced_name, "")
        ):
            self.name_edit.setText(outline.name)
            self._synced_name = outline.name
        self._show_trial("", error=False)
        self._update_status()

    def _mode(self) -> str:
        return "column" if self.column_check.isChecked() else "row"

    @Slot()
    def _update_status(self, *_args) -> None:
        tr = self.language.tr
        try:
            outline = outline_custom_function(self.code_edit.toPlainText())
        except CustomFunctionError as exc:
            self.status_label.setText(str(exc))
            set_label_tone(self.status_label, "error")
            return
        if outline.name != self.name_edit.text().strip():
            self.status_label.setText(
                tr("func.name_mismatch", name=self.name_edit.text().strip() or "—", code=outline.name)
            )
            set_label_tone(self.status_label, "error")
            return
        mode = tr("func.mode_column") if self._mode() == "column" else tr("func.mode_row")
        self.status_label.setText(tr("func.usage", signature=outline.signature, mode=mode))
        card = self.cards.get(self.expanded_key) if self.expanded_key else None
        if card is not None:
            card.signature_label.setText(outline.signature)
            card.mode_badge.setText(
                tr("func.badge_column") if self._mode() == "column" else tr("func.badge_row")
            )
        set_label_tone(self.status_label, "secondary")
        self.trial_edit.setPlaceholderText(
            tr("func.trial_placeholder_column") if self._mode() == "column" else tr("func.trial_placeholder_row")
        )

    @Slot()
    def save_current(self) -> bool:
        key = self.expanded_key
        if key is None or key[0] == "builtin":
            return False
        name = self.name_edit.text().strip()
        try:
            outline = outline_custom_function(self.code_edit.toPlainText())
        except CustomFunctionError as exc:
            self._set_error(str(exc))
            return False
        if outline.name != name:
            self._set_error(self.language.tr("func.name_mismatch", name=name or "—", code=outline.name))
            return False
        try:
            saved = self.templates.save_custom_function(
                self.code_edit.toPlainText(),
                mode=self._mode(),
                note=self.note_edit.toPlainText(),
                old_name=key[1] if key[0] == "custom" else None,
            )
        except Exception as exc:
            self._set_error(str(exc))
            return False
        self._new_draft = None
        self._activate()
        self.expanded_key = None
        self.refresh(("custom", saved.name))
        self._set_notice(self.language.tr("func.saved", name=saved.name))
        return True

    def delete_function(self, name: str) -> bool:
        try:
            deleted = self.templates.delete_custom_function(name)
        except Exception as exc:
            self._set_error(str(exc))
            return False
        self._activate()
        self.expanded_key = None
        self.refresh()
        return deleted

    @Slot()
    def _confirm_delete(self) -> None:
        key = self.expanded_key
        if key is None or key[0] != "custom":
            return
        answer = QMessageBox.question(
            self,
            self.language.tr("func.delete"),
            self.language.tr("func.delete_confirm", name=key[1]),
        )
        if answer == QMessageBox.StandardButton.Yes:
            self.delete_function(key[1])

    # ---- built-in notes -------------------------------------------------

    @Slot()
    def save_note(self) -> bool:
        key = self.expanded_key
        if key is None or key[0] != "builtin":
            return False
        try:
            self.templates.set_builtin_function_note(key[1], self.builtin_note_edit.toPlainText())
        except Exception as exc:
            self._set_notice(str(exc), error=True)
            return False
        self._activate()
        self.expanded_key = None
        self.refresh()
        return True

    @Slot()
    def clear_note(self) -> bool:
        self.builtin_note_edit.clear()
        return self.save_note()

    # ---- import / export ----------------------------------------------

    def import_file(self, path: str | Path, *, replace: bool) -> tuple[tuple[str, ...], tuple[str, ...]]:
        imported, skipped = self.templates.import_custom_functions(path, replace=replace)
        self._activate()
        self.expanded_key = None
        self.refresh()
        return imported, skipped

    @Slot()
    def _choose_import(self) -> None:
        tr = self.language.tr
        path, _filter = QFileDialog.getOpenFileName(self, tr("func.import"), "", "JSON (*.json)")
        if not path:
            return
        try:
            incoming = self.templates.read_custom_function_file(path)
        except Exception as exc:
            self._set_notice(str(exc), error=True)
            return
        existing = set(self._entries)
        conflicts = [entry.name for entry in incoming if entry.name in existing]
        replace = False
        if conflicts:
            answer = QMessageBox.question(
                self,
                tr("func.import"),
                tr("func.import_conflict", names=(", " if self.language.language == "en" else "、").join(conflicts)),
                QMessageBox.StandardButton.Yes
                | QMessageBox.StandardButton.No
                | QMessageBox.StandardButton.Cancel,
            )
            if answer == QMessageBox.StandardButton.Cancel:
                return
            replace = answer == QMessageBox.StandardButton.Yes
        try:
            imported, skipped = self.import_file(path, replace=replace)
        except Exception as exc:
            self._set_notice(str(exc), error=True)
            return
        self._set_notice(tr("func.imported", count=len(imported), skipped=len(skipped)))

    @Slot()
    def _choose_export(self) -> None:
        tr = self.language.tr
        path, _filter = QFileDialog.getSaveFileName(
            self, tr("func.export"), "easyqc_functions.json", "JSON (*.json)"
        )
        if not path:
            return
        try:
            written = self.templates.export_custom_functions(path)
        except Exception as exc:
            self._set_notice(str(exc), error=True)
            return
        self._set_notice(tr("func.exported", path=str(written)))

    def _activate(self) -> None:
        self.templates.activate_custom_functions()
        self.functionsChanged.emit()

    # ---- trial ----------------------------------------------------------

    @Slot()
    def run_trial(self) -> bool:
        """Call the function being edited with literal arguments (not saved)."""

        tr = self.language.tr
        try:
            function = compile_custom_function(self.code_edit.toPlainText(), mode=self._mode())
        except CustomFunctionError as exc:
            self._show_trial(str(exc), error=True)
            return False
        text = self.trial_edit.text().strip()
        try:
            values = ast.literal_eval(f"({text},)") if text else ()
        except (SyntaxError, ValueError) as exc:
            self._show_trial(tr("func.trial_bad_args", error=str(exc)), error=True)
            return False
        if self._mode() == "column":
            values = tuple(
                pd.Series(list(value)) if isinstance(value, (list, tuple)) else value
                for value in values
            )
        call = f"{function.name}({text})"
        try:
            result = function.function(*values)
        except Exception as exc:  # noqa: BLE001 - user code
            self._show_trial(f"{call} → {type(exc).__name__}: {exc}", error=True)
            return False
        shown = repr(result.tolist()) if hasattr(result, "tolist") else repr(result)
        if len(shown) > 400:
            shown = shown[:399] + "…"
        self._show_trial(f"{call} → {shown}", error=False)
        return True

    def _show_trial(self, text: str, *, error: bool) -> None:
        self.trial_result.setText(text)
        self.trial_result.setVisible(bool(text))
        set_label_tone(self.trial_result, "error" if error else "secondary")

    # ---- search and presentation ---------------------------------------

    @Slot()
    def _apply_search(self, *_args) -> None:
        needle = self.search_edit.text().strip().casefold()
        wanted = self.category_combo.currentData()
        visible_by_category: dict[str, int] = {key: 0 for key in CATEGORY_ORDER}
        for key, card in self.cards.items():
            category = getattr(card, "category", "")
            show = (
                key == self.expanded_key
                or (
                    (not wanted or category == wanted)
                    and (not needle or needle in getattr(card, "search_text", ""))
                )
            )
            card.setVisible(show)
            if show:
                visible_by_category[category] = visible_by_category.get(category, 0) + 1
        tr = self.language.tr
        for category, label in self._section_labels.items():
            count = visible_by_category.get(category, 0)
            show_header = count > 0 or (category == "custom" and not needle and wanted in (None, "", "custom"))
            label.setVisible(show_header)
            label.setText(tr("func.section", category=tr(f"func.category.{category}"), count=count))
        self.no_match_label.setVisible(not any(visible_by_category.values()) and bool(needle or wanted))

    def visible_function_names(self) -> tuple[str, ...]:
        return tuple(key[1] for key, card in self.cards.items() if not card.isHidden())

    def _set_error(self, message: str) -> None:
        text = str(message).strip()
        self.error_label.setText(text)
        self.error_label.setVisible(bool(text))

    def _set_notice(self, message: str, *, error: bool = False) -> None:
        text = str(message).strip()
        self.notice_label.setText(text)
        set_label_tone(self.notice_label, "error" if error else "secondary")
        self.notice_label.setVisible(bool(text))

    def retranslate_editors(self) -> None:
        tr = self.language.tr
        self.builtin_note_label.setText(tr("func.note"))
        self.builtin_note_edit.setPlaceholderText(tr("func.builtin_note_placeholder"))
        self.builtin_locked.setText(tr("func.builtin_locked"))
        self.clear_note_button.setText(tr("func.clear_note"))
        self.builtin_cancel_button.setText(tr("cross.cancel"))
        self.save_note_button.setText(tr("func.save_note"))
        self.name_label.setText(tr("func.name"))
        self.name_edit.setPlaceholderText(tr("func.name_placeholder"))
        self.column_check.setText(tr("func.column_mode"))
        self.column_check.setToolTip(tr("func.column_mode_tip"))
        self.note_label.setText(tr("func.note"))
        self.note_edit.setPlaceholderText(tr("func.note_placeholder"))
        self.code_label.setText(tr("func.code"))
        self.trial_label.setText(tr("func.trial"))
        self.trial_button.setText(tr("func.trial_run"))
        self.delete_button.setText(tr("func.delete"))
        self.cancel_button.setText(tr("cross.cancel"))
        self.save_button.setText(tr("func.save"))
        if self.expanded_key is not None and self.expanded_key[0] != "builtin":
            self._update_status()

    @Slot()
    def retranslate_ui(self) -> None:
        tr = self.language.tr
        self.intro_label.setText(tr("func.intro"))
        self.search_edit.setPlaceholderText(tr("func.search_placeholder"))
        current = self.category_combo.currentData()
        self.category_combo.blockSignals(True)
        self.category_combo.clear()
        self.category_combo.addItem(tr("func.category.all"), "")
        for category in CATEGORY_ORDER:
            self.category_combo.addItem(tr(f"func.category.{category}"), category)
        index = self.category_combo.findData(current if current is not None else "")
        self.category_combo.setCurrentIndex(max(index, 0))
        self.category_combo.blockSignals(False)
        self.new_button.setText(tr("func.new"))
        self.new_menu.clear()
        for starter in STARTER_KEYS:
            action = self.new_menu.addAction(tr(f"func.starter.{starter}"))
            action.triggered.connect(lambda _checked=False, key=starter: self.new_function(key))
        self.more_button.setText(tr("func.more"))
        self.import_action.setText(tr("func.import"))
        self.export_action.setText(tr("func.export"))
        self.no_match_label.setText(tr("func.no_match"))
        for key, card in self.cards.items():
            self._fill_card(card, self._payload(key))
        self.retranslate_editors()
        if self.expanded_key is not None and self.expanded_key in self.cards:
            card = self.cards[self.expanded_key]
            card.edit_button.setText(tr("func.collapse"))
            if self.expanded_key[0] == "builtin":
                spec = self._payload(self.expanded_key)
                card.summary_label.setText(
                    spec.description_en if self.language.language == "en" else spec.description_zh
                )
                self.builtin_example.setText(tr("func.example_line", example=spec.example))
            else:
                card.summary_label.hide()
        self._apply_search()


__all__ = ["CATEGORY_ORDER", "CustomFunctionPanel", "FunctionCard", "STARTER_KEYS"]
