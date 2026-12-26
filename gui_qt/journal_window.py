"""Standalone work-journal window: browse, search and write project entries.

One window per main window. It reads the current project's ``journal.json``
through :class:`core.journal_service.JournalService` on every reload, so
entries written by other people on a shared project folder appear when the
window is activated. Automatic entries are read-only; manual entries can be
edited and deleted. An edit is bound to the project it started in, so a
project switch in the main window never redirects an unsaved entry.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Sequence
from pathlib import Path

from PySide6.QtCore import (
    QAbstractListModel,
    QEvent,
    QModelIndex,
    QRect,
    QRectF,
    QSettings,
    QSize,
    Qt,
    Signal,
    Slot,
)
from PySide6.QtGui import (
    QAction, QCloseEvent, QColor, QFont, QFontMetrics, QKeySequence, QPainter, QPen,
    QSyntaxHighlighter, QTextCharFormat,
)
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListView,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSplitter,
    QStackedWidget,
    QStyle,
    QStyledItemDelegate,
    QStyleOptionViewItem,
    QVBoxLayout,
    QWidget,
)

from core.journal_service import (
    AUTO_TAGS,
    MANUAL_TAGS,
    JournalComment,
    JournalConflictError,
    JournalEntry,
    JournalError,
    JournalService,
    default_author,
)
from core.journal_text import ADDED, REMOVED
from gui_qt.empty_state import EmptyStateOverlay
from gui_qt.i18n import (
    ENGLISH_TEXTS,
    MESSAGES,
    LanguageController,
    get_or_create_language_controller,
    protect_user_text,
)
from gui_qt.brand import application_icon
from gui_qt.icons import glyph_icon
from gui_qt.theme import CONTENT_MARGIN, PALETTE, set_button_role, set_label_tone
from models.project import Project

JOURNAL_AUTHOR_KEY = "journal/author"
JOURNAL_GEOMETRY_KEY = "journal/geometry"
JOURNAL_EXPORT_DIR_KEY = "journal/export_dir"

# What a new entry of a type starts with. It becomes part of the journal, so it
# is English in both interface languages; people write under it in any language.
_OUTLINES: dict[str, str] = {
    "issue": "Observation:\nScope:\nSuggested action:\nStatus:",
    "meeting": "Attendees:\nTopics:\nDecisions:\nTo do:",
    "change": "Change:\nReason:\nAffected modules or data:\nEffective from:",
}

# Chip colours per tag: (background, foreground). Automatic entries share one
# calm neutral tone so the manual notes people wrote stand out in the list.
_TAG_TONES: dict[str, tuple[str, str]] = {
    "note": (PALETTE["primary_soft"], PALETTE["primary"]),
    "issue": (PALETTE["warning_soft"], PALETTE["warning"]),
    "meeting": (PALETTE["success_soft"], PALETTE["success"]),
    "change": ("#EDE9FB", "#5B45B0"),
}
_AUTO_TONE = (PALETTE["surface_sunken"], PALETTE["text_secondary"])
# The same tones as theme pill tones, for the detail chip label.
_PILL_TONES = {"note": "accent", "issue": "warning", "meeting": "success", "change": "violet"}


def tag_label(language: LanguageController, tag: str) -> str:
    key = f"journal.tag.{tag}"
    return language.tr(key) if key in MESSAGES else tag


class _ChangeHighlighter(QSyntaxHighlighter):
    """Colors the old and new lines of a change in an automatic entry."""

    def __init__(self, document) -> None:
        super().__init__(document)
        self.enabled = False
        self._formats = {}
        for prefix, tone in ((REMOVED, "danger"), (ADDED, "success")):
            text_format = QTextCharFormat()
            text_format.setForeground(QColor(PALETTE[tone]))
            self._formats[prefix] = text_format

    def highlightBlock(self, text: str) -> None:  # noqa: N802 - Qt override
        if not self.enabled:
            return
        for prefix, text_format in self._formats.items():
            if text.startswith(prefix) or text == prefix.rstrip():
                self.setFormat(0, len(text), text_format)


def tag_tone(entry_or_tag: JournalEntry | str) -> tuple[str, str]:
    if isinstance(entry_or_tag, JournalEntry):
        if entry_or_tag.auto:
            return _AUTO_TONE
        return _TAG_TONES.get(entry_or_tag.tag, _TAG_TONES["note"])
    return _TAG_TONES.get(entry_or_tag, _AUTO_TONE)


def parse_related_ids(text: str) -> tuple[str, ...]:
    """Split a free-form id field on commas, semicolons, spaces or new lines."""

    normalized = str(text or "")
    for separator in (",", "，", ";", "；", "、", "\n", "\t"):
        normalized = normalized.replace(separator, " ")
    result: list[str] = []
    for item in normalized.split():
        if item not in result:
            result.append(item)
    return tuple(result)


class JournalListModel(QAbstractListModel):
    """Newest-first entries for the list view."""

    EntryRole = Qt.ItemDataRole.UserRole + 1

    def __init__(self, language: LanguageController, parent=None) -> None:
        super().__init__(parent)
        self._language = language
        self._entries: tuple[JournalEntry, ...] = ()

    @property
    def entries(self) -> tuple[JournalEntry, ...]:
        return self._entries

    def set_entries(self, entries: Sequence[JournalEntry]) -> None:
        self.beginResetModel()
        self._entries = tuple(entries)
        self.endResetModel()

    def rowCount(self, parent: QModelIndex = QModelIndex()) -> int:  # noqa: N802
        return 0 if parent.isValid() else len(self._entries)

    def data(self, index: QModelIndex, role: int = Qt.ItemDataRole.DisplayRole):
        if not index.isValid() or not 0 <= index.row() < len(self._entries):
            return None
        entry = self._entries[index.row()]
        if role == self.EntryRole:
            return entry
        if role == Qt.ItemDataRole.DisplayRole:
            return entry.title
        if role in (Qt.ItemDataRole.ToolTipRole, Qt.ItemDataRole.AccessibleTextRole):
            return (
                f"{tag_label(self._language, entry.tag)} · {entry.title}\n"
                f"{entry.time} · {entry.author}"
            )
        return None

    def row_for_id(self, entry_id: str) -> int | None:
        for row, entry in enumerate(self._entries):
            if entry.id == entry_id:
                return row
        return None


class JournalEntryDelegate(QStyledItemDelegate):
    """Two-line row: tag chip and title, then time and recorder."""

    H_PAD = 12
    V_PAD = 9
    LINE_GAP = 4

    def __init__(self, language: LanguageController, parent=None) -> None:
        super().__init__(parent)
        self._language = language

    def _fonts(self, option: QStyleOptionViewItem) -> tuple[QFont, QFont, QFont]:
        title = QFont(option.font)
        title.setWeight(QFont.Weight.DemiBold)
        chip = QFont(option.font)
        size = chip.pointSizeF()
        if size > 0:
            chip.setPointSizeF(max(size - 1.5, 7.0))
        chip.setWeight(QFont.Weight.DemiBold)
        meta = QFont(option.font)
        if size > 0:
            meta.setPointSizeF(max(size - 1.0, 7.0))
        return title, chip, meta

    def sizeHint(self, option: QStyleOptionViewItem, index: QModelIndex) -> QSize:  # noqa: N802
        title, _chip, meta = self._fonts(option)
        height = (
            self.V_PAD * 2
            + QFontMetrics(title).height()
            + self.LINE_GAP
            + QFontMetrics(meta).height()
            + 2
        )
        return QSize(240, height)

    def paint(self, painter: QPainter, option: QStyleOptionViewItem, index: QModelIndex) -> None:
        entry = index.data(JournalListModel.EntryRole)
        if not isinstance(entry, JournalEntry):
            super().paint(painter, option, index)
            return
        painter.save()
        try:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            rect = option.rect
            selected = bool(option.state & QStyle.StateFlag.State_Selected)
            hovered = bool(option.state & QStyle.StateFlag.State_MouseOver)
            if selected:
                painter.fillRect(rect, QColor(PALETTE["primary_soft"]))
                painter.fillRect(
                    QRect(rect.left(), rect.top(), 3, rect.height()),
                    QColor(PALETTE["primary"]),
                )
            elif hovered:
                painter.fillRect(rect, QColor(PALETTE["surface_subtle"]))
            painter.setPen(QPen(QColor(PALETTE["border"]), 1))
            painter.drawLine(rect.left(), rect.bottom(), rect.right(), rect.bottom())

            title_font, chip_font, meta_font = self._fonts(option)
            title_metrics = QFontMetrics(title_font)
            chip_metrics = QFontMetrics(chip_font)
            meta_metrics = QFontMetrics(meta_font)
            left = rect.left() + self.H_PAD
            right = rect.right() - self.H_PAD
            top = rect.top() + self.V_PAD

            label = tag_label(self._language, entry.tag)
            chip_width = chip_metrics.horizontalAdvance(label) + 12
            chip_height = chip_metrics.height() + 2
            chip_rect = QRectF(
                left,
                top + (title_metrics.height() - chip_height) / 2,
                chip_width,
                chip_height,
            )
            background, foreground = tag_tone(entry)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(background))
            painter.drawRoundedRect(chip_rect, chip_height / 2, chip_height / 2)
            painter.setFont(chip_font)
            painter.setPen(QColor(foreground))
            painter.drawText(chip_rect, Qt.AlignmentFlag.AlignCenter, label)

            title_left = int(chip_rect.right()) + 8
            painter.setFont(title_font)
            painter.setPen(QColor(PALETTE["text"]))
            title = title_metrics.elidedText(
                entry.title,
                Qt.TextElideMode.ElideRight,
                max(right - title_left, 0),
            )
            painter.drawText(
                QRect(title_left, top, max(right - title_left, 0), title_metrics.height()),
                Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                title,
            )

            meta_parts = [entry.time[:16], entry.author]
            if entry.ids:
                meta_parts.append(
                    entry.ids[0]
                    if len(entry.ids) == 1
                    else self._language.tr("journal.list.ids", count=len(entry.ids))
                )
            if entry.comments:
                meta_parts.append(
                    self._language.tr("journal.comments", count=len(entry.comments))
                )
            meta_top = top + title_metrics.height() + self.LINE_GAP
            painter.setFont(meta_font)
            painter.setPen(QColor(PALETTE["text_tertiary"]))
            painter.drawText(
                QRect(left, meta_top, max(right - left, 0), meta_metrics.height()),
                Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                meta_metrics.elidedText(
                    " · ".join(meta_parts),
                    Qt.TextElideMode.ElideRight,
                    max(right - left, 0),
                ),
            )
        finally:
            painter.restore()


class QtJournalWindow(QMainWindow):
    """Browse and write the current project's work journal."""

    entrySaved = Signal(str)

    FILTER_ALL = "all"
    FILTER_MANUAL = "manual"
    FILTER_AUTO = "auto"
    PAGE_PLACEHOLDER, PAGE_VIEW, PAGE_EDIT = range(3)

    def __init__(
        self,
        journal: JournalService,
        project_provider: Callable[[], Project | None],
        *,
        language: LanguageController | None = None,
        settings: QSettings | None = None,
    ) -> None:
        super().__init__(None)
        if not isinstance(journal, JournalService):
            raise TypeError("QtJournalWindow requires JournalService")
        if not callable(project_provider):
            raise TypeError("QtJournalWindow requires a project provider")
        self.journal = journal
        self._project_provider = project_provider
        self.language = language or get_or_create_language_controller()
        self.settings = settings if settings is not None else QSettings()
        self._project: Project | None = None
        self._all_entries: tuple[JournalEntry, ...] = ()
        self._filtering = False
        self._shown_signature: tuple | None = None
        self._load_error = ""
        self._editing: JournalEntry | None = None
        self._edit_project: Project | None = None
        self._edit_baseline: tuple[str, str, str, str, str] | None = None
        self._reload_deferred = False
        self._last_template = ""
        self._notice = ""
        self._notice_error = False

        self.setObjectName("qtJournalWindow")
        self.setWindowIcon(application_icon())
        self._build_ui()
        self._restore_geometry()
        self.language.languageChanged.connect(self.retranslate_ui)
        self.language.register_root(self)
        self.retranslate_ui()
        self.reload()
        self.list_view.setFocus()

    # ------------------------------------------------------------------ build
    def _build_ui(self) -> None:
        root = QWidget(self)
        root.setObjectName("journalRoot")
        layout = QVBoxLayout(root)
        layout.setContentsMargins(CONTENT_MARGIN, 14, CONTENT_MARGIN, CONTENT_MARGIN)
        layout.setSpacing(12)

        header = QWidget(root)
        header.setObjectName("journalHeader")
        header_layout = QHBoxLayout(header)
        header_layout.setContentsMargins(0, 0, 0, 0)
        header_layout.setSpacing(10)
        self.heading_label = QLabel("", header)
        self.heading_label.setObjectName("journalHeading")
        header_layout.addWidget(self.heading_label)
        self.project_label = QLabel("", header)
        self.project_label.setObjectName("journalProject")
        self.project_label.setProperty("role", "secondary")
        protect_user_text(self.project_label, "text")
        header_layout.addWidget(self.project_label)
        header_layout.addStretch(1)
        self.author_label = QLabel("", header)
        self.author_label.setProperty("role", "secondary")
        header_layout.addWidget(self.author_label)
        self.author_edit = QLineEdit(header)
        self.author_edit.setObjectName("journalAuthor")
        self.author_edit.setMaxLength(64)
        self.author_edit.setFixedWidth(170)
        self.author_edit.setText(self.journal.author)
        protect_user_text(self.author_edit, "text", "placeholder")
        self.author_edit.editingFinished.connect(self._author_edited)
        self.author_label.setBuddy(self.author_edit)
        header_layout.addWidget(self.author_edit)
        layout.addWidget(header)

        self.banner_label = QLabel("", root)
        self.banner_label.setObjectName("journalBanner")
        self.banner_label.setProperty("tone", "warning")
        self.banner_label.setWordWrap(True)
        self.banner_label.hide()
        protect_user_text(self.banner_label, "text")
        layout.addWidget(self.banner_label)

        self.splitter = QSplitter(Qt.Orientation.Horizontal, root)
        self.splitter.setObjectName("journalSplitter")
        self.splitter.setChildrenCollapsible(False)
        self.splitter.setHandleWidth(12)
        self.splitter.addWidget(self._build_list_panel())
        self.splitter.addWidget(self._build_detail_panel())
        self.splitter.setStretchFactor(0, 0)
        self.splitter.setStretchFactor(1, 1)
        self.splitter.setSizes([360, 620])
        layout.addWidget(self.splitter, 1)
        self.setCentralWidget(root)

        self.new_action = QAction(self)
        self.new_action.setShortcut(QKeySequence.StandardKey.New)
        self.new_action.triggered.connect(lambda _checked=False: self.start_new_entry())
        self.addAction(self.new_action)
        self.find_action = QAction(self)
        self.find_action.setShortcut(QKeySequence.StandardKey.Find)
        self.find_action.triggered.connect(lambda _checked=False: self._focus_search())
        self.addAction(self.find_action)
        self.save_action = QAction(self)
        self.save_action.setShortcut(QKeySequence.StandardKey.Save)
        self.save_action.triggered.connect(lambda _checked=False: self.save_edit())
        self.addAction(self.save_action)
        self.cancel_action = QAction(self)
        self.cancel_action.setShortcut(QKeySequence(Qt.Key.Key_Escape))
        self.cancel_action.triggered.connect(lambda _checked=False: self._escape_pressed())
        self.addAction(self.cancel_action)
        self.resize(1000, 640)

    def _build_list_panel(self) -> QWidget:
        panel = QFrame(self)
        panel.setObjectName("journalListPanel")
        panel.setProperty("surface", "true")
        panel.setMinimumWidth(300)
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(12, 12, 12, 10)
        layout.setSpacing(8)

        controls = QHBoxLayout()
        controls.setSpacing(8)
        self.search_edit = QLineEdit(panel)
        self.search_edit.setObjectName("journalSearch")
        self.search_edit.setClearButtonEnabled(True)
        protect_user_text(self.search_edit, "text")
        self.search_edit.textChanged.connect(lambda _text: self._apply_filter())
        controls.addWidget(self.search_edit, 1)
        self.new_button = QPushButton("", panel)
        self.new_button.setObjectName("journalNewButton")
        set_button_role(self.new_button, "primary")
        self.new_button.clicked.connect(lambda _checked=False: self.start_new_entry())
        controls.addWidget(self.new_button)
        layout.addLayout(controls)

        filter_row = QHBoxLayout()
        filter_row.setSpacing(8)
        self.type_filter = QComboBox(panel)
        self.type_filter.setObjectName("journalTypeFilter")
        self.type_filter.currentIndexChanged.connect(lambda _index: self._apply_filter())
        filter_row.addWidget(self.type_filter, 1)
        self.export_button = QPushButton("", panel)
        self.export_button.setObjectName("journalExportButton")
        self.export_button.clicked.connect(lambda _checked=False: self._choose_export())
        filter_row.addWidget(self.export_button)
        layout.addLayout(filter_row)

        self.list_model = JournalListModel(self.language, self)
        self.list_view = QListView(panel)
        self.list_view.setObjectName("journalList")
        self.list_view.setModel(self.list_model)
        self.list_view.setItemDelegate(JournalEntryDelegate(self.language, self.list_view))
        self.list_view.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.list_view.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.list_view.setUniformItemSizes(True)
        self.list_view.setMouseTracking(True)
        self.list_view.setFrameShape(QFrame.Shape.NoFrame)
        self.list_view.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.list_view.selectionModel().currentChanged.connect(self._current_changed)
        layout.addWidget(self.list_view, 1)
        self.empty_state = EmptyStateOverlay(
            self.list_view,
            glyph="journal",
            title_key="journal.empty.title",
            hint_key="journal.empty.hint",
            language=self.language,
        )

        self.count_label = QLabel("", panel)
        self.count_label.setObjectName("journalCount")
        self.count_label.setProperty("role", "tertiary")
        layout.addWidget(self.count_label)
        return panel

    def _build_detail_panel(self) -> QWidget:
        panel = QFrame(self)
        panel.setObjectName("journalDetailPanel")
        panel.setProperty("surface", "true")
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(20, 18, 20, 16)
        layout.setSpacing(0)
        self.detail_stack = QStackedWidget(panel)
        self.detail_stack.setObjectName("journalDetailStack")
        layout.addWidget(self.detail_stack)

        self.placeholder_label = QLabel("", self.detail_stack)
        self.placeholder_label.setObjectName("journalPlaceholder")
        self.placeholder_label.setProperty("role", "tertiary")
        self.placeholder_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.placeholder_label.setWordWrap(True)
        self.detail_stack.addWidget(self.placeholder_label)
        self.detail_stack.addWidget(self._build_view_page())
        self.detail_stack.addWidget(self._build_edit_page())
        return panel

    def _build_view_page(self) -> QWidget:
        page = QWidget(self.detail_stack)
        page.setObjectName("journalViewPage")
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)

        chip_row = QHBoxLayout()
        chip_row.setSpacing(8)
        self.view_tag_label = QLabel("", page)
        self.view_tag_label.setObjectName("journalTagChip")
        # The pill role must be present at first polish so its padding applies;
        # later only the colour tone changes.
        self.view_tag_label.setProperty("role", "pill")
        chip_row.addWidget(self.view_tag_label)
        self.view_kind_label = QLabel("", page)
        self.view_kind_label.setProperty("role", "tertiary")
        chip_row.addWidget(self.view_kind_label)
        chip_row.addStretch(1)
        layout.addLayout(chip_row)

        self.view_title_label = QLabel("", page)
        self.view_title_label.setObjectName("journalTitle")
        self.view_title_label.setWordWrap(True)
        self.view_title_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.view_title_label.setTextFormat(Qt.TextFormat.PlainText)
        protect_user_text(self.view_title_label, "text")
        layout.addWidget(self.view_title_label)

        self.view_meta_label = QLabel("", page)
        self.view_meta_label.setObjectName("journalMeta")
        self.view_meta_label.setProperty("role", "secondary")
        self.view_meta_label.setTextFormat(Qt.TextFormat.PlainText)
        protect_user_text(self.view_meta_label, "text")
        layout.addWidget(self.view_meta_label)

        self.view_related_label = QLabel("", page)
        self.view_related_label.setObjectName("journalRelated")
        self.view_related_label.setProperty("role", "secondary")
        self.view_related_label.setWordWrap(True)
        self.view_related_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.view_related_label.setTextFormat(Qt.TextFormat.PlainText)
        protect_user_text(self.view_related_label, "text")
        layout.addWidget(self.view_related_label)
        layout.addSpacing(6)

        self.view_text = QPlainTextEdit(page)
        self.view_text.setObjectName("journalText")
        self.view_text.setReadOnly(True)
        self.view_text.setFrameShape(QFrame.Shape.NoFrame)
        self.view_text.document().setDocumentMargin(0)
        self._change_highlighter = _ChangeHighlighter(self.view_text.document())
        layout.addWidget(self.view_text, 1)

        self.comments_heading = QLabel("", page)
        self.comments_heading.setObjectName("journalCommentsHeading")
        self.comments_heading.setIndent(0)
        layout.addWidget(self.comments_heading)
        self.comments_area = QScrollArea(page)
        self.comments_area.setObjectName("journalComments")
        self.comments_area.setWidgetResizable(True)
        self.comments_area.setFrameShape(QFrame.Shape.NoFrame)
        self.comments_area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.comments_area.viewport().installEventFilter(self)
        layout.addWidget(self.comments_area)

        actions = QHBoxLayout()
        actions.setSpacing(8)
        self.view_hint_label = QLabel("", page)
        self.view_hint_label.setProperty("role", "tertiary")
        self.view_hint_label.setWordWrap(True)
        actions.addWidget(self.view_hint_label, 1)
        self.comment_button = QPushButton("", page)
        self.comment_button.setObjectName("journalCommentButton")
        self.comment_button.clicked.connect(lambda _checked=False: self.add_comment())
        actions.addWidget(self.comment_button)
        self.delete_button = QPushButton("", page)
        self.delete_button.setObjectName("journalDeleteButton")
        set_button_role(self.delete_button, "quiet")
        self.delete_button.clicked.connect(lambda _checked=False: self.delete_selected())
        actions.addWidget(self.delete_button)
        self.edit_button = QPushButton("", page)
        self.edit_button.setObjectName("journalEditButton")
        self.edit_button.clicked.connect(lambda _checked=False: self.edit_selected())
        actions.addWidget(self.edit_button)
        layout.addLayout(actions)
        return page

    def _build_edit_page(self) -> QWidget:
        page = QWidget(self.detail_stack)
        page.setObjectName("journalEditPage")
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)

        self.edit_heading = QLabel("", page)
        self.edit_heading.setObjectName("journalEditHeading")
        layout.addWidget(self.edit_heading)

        form = QFormLayout()
        form.setHorizontalSpacing(12)
        form.setVerticalSpacing(10)
        form.setLabelAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        self.type_label = QLabel("", page)
        self.type_combo = QComboBox(page)
        self.type_combo.setObjectName("journalTypeCombo")
        self.type_combo.currentIndexChanged.connect(self._edit_type_changed)
        form.addRow(self.type_label, self.type_combo)
        self.title_label = QLabel("", page)
        self.title_edit = QLineEdit(page)
        self.title_edit.setObjectName("journalTitleEdit")
        self.title_edit.setMaxLength(200)
        protect_user_text(self.title_edit, "text")
        form.addRow(self.title_label, self.title_edit)
        self.ids_label = QLabel("", page)
        self.ids_edit = QLineEdit(page)
        self.ids_edit.setObjectName("journalIdsEdit")
        protect_user_text(self.ids_edit, "text")
        form.addRow(self.ids_label, self.ids_edit)
        self.module_label = QLabel("", page)
        self.module_edit = QLineEdit(page)
        self.module_edit.setObjectName("journalModuleEdit")
        protect_user_text(self.module_edit, "text")
        form.addRow(self.module_label, self.module_edit)
        layout.addLayout(form)

        self.text_label = QLabel("", page)
        layout.addWidget(self.text_label)
        self.text_edit = QPlainTextEdit(page)
        self.text_edit.setObjectName("journalTextEdit")
        self.text_edit.setTabChangesFocus(True)
        layout.addWidget(self.text_edit, 1)

        self.edit_error_label = QLabel("", page)
        self.edit_error_label.setProperty("role", "error")
        self.edit_error_label.setWordWrap(True)
        self.edit_error_label.hide()
        protect_user_text(self.edit_error_label, "text")
        layout.addWidget(self.edit_error_label)

        actions = QHBoxLayout()
        actions.setSpacing(8)
        self.edit_hint_label = QLabel("", page)
        self.edit_hint_label.setProperty("role", "tertiary")
        actions.addWidget(self.edit_hint_label, 1)
        self.cancel_button = QPushButton("", page)
        self.cancel_button.setObjectName("journalCancelButton")
        self.cancel_button.clicked.connect(lambda _checked=False: self.cancel_edit())
        actions.addWidget(self.cancel_button)
        self.save_button = QPushButton("", page)
        self.save_button.setObjectName("journalSaveButton")
        set_button_role(self.save_button, "primary")
        self.save_button.clicked.connect(lambda _checked=False: self.save_edit())
        actions.addWidget(self.save_button)
        layout.addLayout(actions)
        return page

    # -------------------------------------------------------------- language
    @Slot()
    @Slot(str)
    def retranslate_ui(self, _language: str | None = None) -> None:
        tr = self.language.tr
        self.heading_label.setText(tr("journal.title"))
        self.author_label.setText(tr("journal.author"))
        self.author_edit.setToolTip(tr("journal.author.hint"))
        self.author_edit.setAccessibleName(tr("journal.author"))
        self.author_edit.setPlaceholderText(default_author())
        self.search_edit.setPlaceholderText(tr("journal.search"))
        self.search_edit.setAccessibleName(tr("journal.search"))
        self.new_button.setText(tr("journal.new"))
        self.new_button.setToolTip(tr("journal.new.tooltip"))
        self.new_button.setIcon(glyph_icon("plus", "#FFFFFF", size=16))
        self.export_button.setText(tr("journal.export"))
        self.export_button.setToolTip(tr("journal.export.tooltip"))
        self.list_view.setAccessibleName(tr("journal.list"))
        self.type_filter.setAccessibleName(tr("journal.filter"))
        self._populate_type_filter()
        self.comment_button.setText(tr("journal.comment.add"))
        self.comment_button.setToolTip(tr("journal.comment.add.tooltip"))
        self.edit_button.setText(tr("journal.edit"))
        self.delete_button.setText(tr("journal.delete"))
        self.type_label.setText(tr("journal.field.type"))
        self.title_label.setText(tr("journal.field.title"))
        self.ids_label.setText(tr("journal.field.ids"))
        self.ids_edit.setPlaceholderText(tr("journal.field.ids.placeholder"))
        self.module_label.setText(tr("journal.field.module"))
        self.text_label.setText(tr("journal.field.text"))
        self.cancel_button.setText(tr("journal.cancel"))
        self.save_button.setText(tr("journal.save"))
        self.edit_hint_label.setText(tr("journal.edit.hint"))
        self._populate_type_combo()
        self._update_title_and_header()
        self._update_count()
        self._show_selected()
        if self._editing is not None or self.detail_stack.currentIndex() == self.PAGE_EDIT:
            self.edit_heading.setText(
                tr("journal.edit.heading") if self._editing is not None else tr("journal.new.heading")
            )
        self._update_banner()

    def _populate_type_filter(self) -> None:
        current = self.type_filter.currentData() or self.FILTER_ALL
        self.type_filter.blockSignals(True)
        self.type_filter.clear()
        self.type_filter.addItem(self.language.tr("journal.filter.all"), self.FILTER_ALL)
        self.type_filter.addItem(self.language.tr("journal.filter.manual"), self.FILTER_MANUAL)
        self.type_filter.addItem(self.language.tr("journal.filter.auto"), self.FILTER_AUTO)
        for tag in (*MANUAL_TAGS, *AUTO_TAGS):
            self.type_filter.addItem(tag_label(self.language, tag), tag)
        index = self.type_filter.findData(current)
        self.type_filter.setCurrentIndex(max(index, 0))
        self.type_filter.blockSignals(False)

    def _populate_type_combo(self) -> None:
        current = self.type_combo.currentData()
        self.type_combo.blockSignals(True)
        self.type_combo.clear()
        for tag in MANUAL_TAGS:
            self.type_combo.addItem(tag_label(self.language, tag), tag)
        index = self.type_combo.findData(current)
        self.type_combo.setCurrentIndex(max(index, 0))
        self.type_combo.blockSignals(False)

    # --------------------------------------------------------------- loading
    @property
    def project(self) -> Project | None:
        return self._project

    @property
    def entries(self) -> tuple[JournalEntry, ...]:
        return self._all_entries

    @property
    def visible_entries(self) -> tuple[JournalEntry, ...]:
        return self.list_model.entries

    @property
    def editing(self) -> bool:
        return self.detail_stack.currentIndex() == self.PAGE_EDIT

    def _journal_signature(self) -> tuple:
        """Which project's file, and which state of it, is on show."""

        project = self._project_provider()
        if project is None:
            return (None,)
        path = self.journal.path(project)
        try:
            info = path.stat()
        except OSError:
            return (str(path), None)
        return (str(path), info.st_ino, info.st_mtime_ns, info.st_size)

    def _reload_if_changed(self) -> None:
        """What the window does on being activated: re-reading a long journal
        each time would hold it up and lose the place in the list."""

        if self._shown_signature != self._journal_signature():
            self.reload()
        else:
            self._update_banner()

    def reload(self) -> None:
        """Re-read the current project's journal, keeping the selection."""

        if self.editing:
            self._reload_deferred = True
            return
        self._reload_deferred = False
        selected = self.selected_entry()
        previous = self._project
        self._project = self._project_provider()
        if self._project is not previous:
            self._notice = ""
        self._load_error = ""
        self._shown_signature = self._journal_signature()
        if self._project is None:
            self._all_entries = ()
        else:
            try:
                self._all_entries = self.journal.load(self._project)
            except JournalError as exc:
                self._all_entries = ()
                self._load_error = str(exc)
        self._update_title_and_header()
        self._apply_filter(preferred_id=selected.id if selected is not None else None)
        self._update_banner()

    def _apply_filter(self, *, preferred_id: str | None = None) -> None:
        if preferred_id is None:
            current = self.selected_entry()
            if current is None and self.editing:
                current = self._editing
            preferred_id = current.id if current is not None else None
        query = self.search_edit.text()
        kind = self.type_filter.currentData() or self.FILTER_ALL
        visible = [
            entry
            for entry in reversed(self._all_entries)
            if entry.matches(query)
            and (
                kind == self.FILTER_ALL
                or (kind == self.FILTER_MANUAL and not entry.auto)
                or (kind == self.FILTER_AUTO and entry.auto)
                or entry.tag == kind
            )
        ]
        # The list moving under an entry that is being edited is not leaving it.
        self._filtering = True
        try:
            self.list_model.set_entries(visible)
            self._sync_empty_state()
            row = self.list_model.row_for_id(preferred_id) if preferred_id else None
            if row is not None:
                self.list_view.setCurrentIndex(self.list_model.index(row, 0))
        finally:
            self._filtering = False
        self._update_count()
        self._show_selected()

    def _sync_empty_state(self) -> None:
        if self._project is None:
            keys = ("journal.empty.no_project.title", "journal.empty.no_project.hint")
        elif self._all_entries:
            keys = ("journal.empty.no_match.title", "journal.empty.no_match.hint")
        else:
            keys = ("journal.empty.title", "journal.empty.hint")
        self.empty_state.set_keys(*keys)
        self.empty_state.sync()
        self.new_button.setEnabled(self._project is not None)
        self.new_action.setEnabled(self._project is not None)
        self.export_button.setEnabled(bool(self.list_model.entries))

    def _update_count(self) -> None:
        total = len(self._all_entries)
        shown = self.list_model.rowCount()
        if total == 0:
            self.count_label.setText("")
        elif shown == total:
            self.count_label.setText(self.language.tr("journal.count", total=total))
        else:
            self.count_label.setText(
                self.language.tr("journal.count.filtered", shown=shown, total=total)
            )

    def _update_title_and_header(self) -> None:
        project = self._edit_project if self.editing and self._edit_project else self._project
        name = project.name if project is not None else ""
        self.project_label.setText(name)
        self.setWindowTitle(
            f"EasyQC · {self.language.tr('journal.title')}" + (f" · {name}" if name else "")
        )

    # ---------------------------------------------------------------- export
    def export_entries(self, path: str | Path, fmt: str | None = None) -> Path:
        """Write the entries shown in the list, oldest first, as .md or .json."""

        target = Path(path)
        kind = (fmt or target.suffix.lstrip(".")).casefold()
        if kind not in {"md", "markdown", "json"}:
            kind = "md"
            target = target.with_suffix(".md")
        elif not target.suffix:
            target = target.with_suffix(".json" if kind == "json" else ".md")
        entries = tuple(reversed(self.list_model.entries))
        name = self._project.name if self._project is not None else ""
        if kind == "json":
            content = self.journal.export_json(entries, project_name=name)
        else:
            content = self.journal.export_markdown(
                entries,
                project_name=name,
                tag_label=lambda tag: tag_label(ENGLISH_TEXTS, tag),
            )
        return self.journal.write_export(target, content)

    def _choose_export(self) -> None:
        if not self.list_model.entries:
            return
        tr = self.language.tr
        name = self._project.name if self._project is not None else "easyqc"
        start = self.settings.value(JOURNAL_EXPORT_DIR_KEY, "", str) or str(Path.home())
        markdown_filter = "Markdown (*.md)"
        json_filter = "JSON (*.json)"
        path, selected = QFileDialog.getSaveFileName(
            self,
            tr("journal.export.title"),
            str(Path(start) / f"{name}_journal.md"),
            f"{markdown_filter};;{json_filter}",
        )
        if not path:
            return
        fmt = Path(path).suffix.lstrip(".") or ("json" if selected == json_filter else "md")
        try:
            written = self.export_entries(path, fmt)
        except (OSError, ValueError) as exc:
            self._notice = tr("journal.export.failed", message=str(exc))
            self._notice_error = True
        else:
            self.settings.setValue(JOURNAL_EXPORT_DIR_KEY, str(written.parent))
            self._notice = tr(
                "journal.export.done", count=len(self.list_model.entries), path=str(written)
            )
            self._notice_error = False
        self._update_banner()

    def _update_banner(self) -> None:
        message = ""
        if self._load_error:
            message = self.language.tr("journal.error.load", message=self._load_error)
        elif self.journal.last_auto_error:
            message = self.language.tr(
                "journal.error.auto", message=self.journal.last_auto_error
            )
        error = bool(message)
        if not message and self._notice:
            message = self._notice
            error = self._notice_error
        tone = "warning" if error else "info"
        if self.banner_label.property("tone") != tone:
            self.banner_label.setProperty("tone", tone)
            self.banner_label.style().unpolish(self.banner_label)
            self.banner_label.style().polish(self.banner_label)
        self.banner_label.setText(message)
        self.banner_label.setVisible(bool(message))

    # ------------------------------------------------------------- selection
    def selected_entry(self) -> JournalEntry | None:
        index = self.list_view.currentIndex()
        if not index.isValid():
            return None
        entry = index.data(JournalListModel.EntryRole)
        return entry if isinstance(entry, JournalEntry) else None

    def select_entry(self, entry_id: str) -> bool:
        row = self.list_model.row_for_id(entry_id)
        if row is None:
            return False
        self.list_view.setCurrentIndex(self.list_model.index(row, 0))
        return True

    @Slot(QModelIndex, QModelIndex)
    def _current_changed(self, current: QModelIndex, previous: QModelIndex) -> None:
        if self._filtering:
            return
        if self.editing and current.isValid() and current != previous:
            if not self._confirm_discard():
                self.list_view.selectionModel().blockSignals(True)
                self.list_view.setCurrentIndex(previous)
                self.list_view.selectionModel().blockSignals(False)
                return
            self._leave_edit()
        self._show_selected()

    def _show_selected(self) -> None:
        if self.editing:
            return
        entry = self.selected_entry()
        if entry is None:
            if self._project is None:
                text = self.language.tr("journal.placeholder.no_project")
            elif self._all_entries:
                text = self.language.tr("journal.placeholder.select")
            else:
                text = self.language.tr("journal.placeholder.empty")
            self.placeholder_label.setText(text)
            self.detail_stack.setCurrentIndex(self.PAGE_PLACEHOLDER)
            return
        tr = self.language.tr
        self.view_tag_label.setText(tag_label(self.language, entry.tag))
        set_label_tone(
            self.view_tag_label,
            "pill",
            None if entry.auto else _PILL_TONES.get(entry.tag, "accent"),
        )
        self.view_kind_label.setText(tr("journal.kind.auto") if entry.auto else tr("journal.kind.manual"))
        self.view_title_label.setText(entry.title)
        meta = [entry.time, entry.author]
        if entry.version:
            meta.append(f"EasyQC {entry.version}")
        self.view_meta_label.setText(" · ".join(meta))
        related: list[str] = []
        if entry.ids:
            related.append(tr("journal.related.ids", ids=", ".join(entry.ids)))
        if entry.module:
            related.append(tr("journal.related.module", module=entry.module))
        self.view_related_label.setText("\n".join(related))
        self.view_related_label.setVisible(bool(related))
        self._change_highlighter.enabled = entry.auto
        self.view_text.setPlainText(entry.text or "")
        self._show_comments(entry)
        self.comment_button.setVisible(entry.auto)
        self.edit_button.setVisible(not entry.auto)
        self.delete_button.setVisible(not entry.auto)
        self.view_hint_label.setText(tr("journal.auto.hint") if entry.auto else "")
        self.detail_stack.setCurrentIndex(self.PAGE_VIEW)

    # -------------------------------------------------------------- comments
    MAX_COMMENTS_HEIGHT = 200

    def _show_comments(self, entry: JournalEntry) -> None:
        """List the entry's comments below its text, oldest first."""

        shown = bool(entry.comments)
        self.comments_heading.setVisible(shown)
        self.comments_area.setVisible(shown)
        if not shown:
            return
        tr = self.language.tr
        self.comments_heading.setText(tr("journal.comments", count=len(entry.comments)))
        content = QWidget()
        content.setObjectName("journalCommentsContent")
        column = QVBoxLayout(content)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(2)
        for comment in entry.comments:
            head = QHBoxLayout()
            head.setSpacing(4)
            meta = QLabel(f"{comment.time} · {comment.author}", content)
            meta.setProperty("role", "secondary")
            protect_user_text(meta, "text")
            head.addWidget(meta, 1)
            for key, action in (
                ("journal.edit", self.edit_comment), ("journal.delete", self.delete_comment)
            ):
                button = QPushButton(tr(key), content)
                set_button_role(button, "quiet")
                button.clicked.connect(
                    lambda _checked=False, run=action, item=comment: run(item)
                )
                head.addWidget(button)
            column.addLayout(head)
            text = QLabel(comment.text, content)
            text.setTextFormat(Qt.TextFormat.PlainText)
            text.setWordWrap(True)
            text.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            protect_user_text(text, "text")
            column.addWidget(text)
            column.addSpacing(6)
        column.addStretch(1)
        self.comments_area.setWidget(content)
        # Their styles set the heights that _fit_comments measures.
        for child in content.findChildren(QWidget):
            child.ensurePolished()
        self._fit_comments()

    def _fit_comments(self) -> None:
        """As high as the comments need, up to a limit; longer ones scroll."""

        content = self.comments_area.widget()
        if content is None:
            return
        needed = content.layout().totalHeightForWidth(self.comments_area.viewport().width())
        self.comments_area.setFixedHeight(min(max(needed, 1), self.MAX_COMMENTS_HEIGHT))

    @Slot()
    def add_comment(self) -> bool:
        return self._write_comment(
            self.language.tr("journal.comment.add"),
            "",
            lambda entry, text: self.journal.add_comment(self._project, entry, text),
        )

    def edit_comment(self, comment: JournalComment) -> bool:
        return self._write_comment(
            self.language.tr("journal.comment.edit"),
            comment.text,
            lambda entry, text: self.journal.update_comment(self._project, entry, comment, text),
        )

    def _write_comment(
        self,
        title: str,
        text: str,
        save: Callable[[JournalEntry, str], JournalEntry],
    ) -> bool:
        entry = self.selected_entry()
        if entry is None or not entry.auto or self._project is None:
            return False
        while True:
            text, accepted = QInputDialog.getMultiLineText(
                self, title, self.language.tr("journal.comment.prompt", title=entry.title), text
            )
            if not accepted:
                return False
            try:
                save(entry, text)
            except JournalConflictError as exc:
                # The same save would fail for ever. What was typed goes on as
                # a new comment, if the entry is still there.
                QMessageBox.warning(self, title, self.language.translate_source(str(exc)))
                self.reload()
                entry = next((item for item in self._all_entries if item.id == entry.id), None)
                if entry is None:
                    return False
                title = self.language.tr("journal.comment.add")
                save = lambda target, typed: self.journal.add_comment(  # noqa: E731
                    self._project, target, typed
                )
                continue
            except JournalError as exc:
                # Ask again with what was typed, so that nothing is lost.
                QMessageBox.warning(self, title, self.language.translate_source(str(exc)))
                continue
            self.reload()
            return True

    def delete_comment(self, comment: JournalComment) -> bool:
        entry = self.selected_entry()
        if entry is None or self._project is None:
            return False
        title = self.language.tr("journal.comment.delete")
        answer = QMessageBox.question(
            self,
            title,
            self.language.tr("journal.comment.delete.confirm"),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return False
        try:
            self.journal.delete_comment(self._project, entry, comment)
        except JournalError as exc:
            QMessageBox.warning(self, title, self.language.translate_source(str(exc)))
        self.reload()
        return True

    # --------------------------------------------------------------- editing
    def start_new_entry(
        self,
        *,
        tag: str = "note",
        ids: Iterable[str] = (),
        module: str = "",
        title: str = "",
    ) -> bool:
        """Open the editor for a new entry, optionally prefilled."""

        if self.editing:
            if not self._confirm_discard():
                return False
            self._leave_edit()
        if self._project is None:
            self.reload()
        if self._project is None:
            self._show_selected()
            return False
        self._editing = None
        self._edit_project = self._project
        self.edit_heading.setText(self.language.tr("journal.new.heading"))
        index = self.type_combo.findData(tag if tag in MANUAL_TAGS else "note")
        self.type_combo.blockSignals(True)
        self.type_combo.setCurrentIndex(max(index, 0))
        self.type_combo.blockSignals(False)
        selected_tag = str(self.type_combo.currentData())
        self.title_edit.setText(title)
        self.ids_edit.setText(", ".join(str(item) for item in ids))
        self.module_edit.setText(module)
        self._last_template = _OUTLINES.get(selected_tag, "")
        self.text_edit.setPlainText(self._last_template)
        selection = self.list_view.selectionModel()
        selection.blockSignals(True)
        self.list_view.setCurrentIndex(QModelIndex())
        selection.clearSelection()
        selection.blockSignals(False)
        self.list_view.viewport().update()
        self._enter_edit()
        return True

    @Slot()
    def edit_selected(self) -> bool:
        entry = self.selected_entry()
        if entry is None or entry.auto or self._project is None:
            return False
        self._editing = entry
        self._edit_project = self._project
        self.edit_heading.setText(self.language.tr("journal.edit.heading"))
        index = self.type_combo.findData(entry.tag)
        self.type_combo.blockSignals(True)
        if index < 0:
            self.type_combo.addItem(tag_label(self.language, entry.tag), entry.tag)
            index = self.type_combo.count() - 1
        self.type_combo.setCurrentIndex(index)
        self.type_combo.blockSignals(False)
        self.title_edit.setText(entry.title)
        self.ids_edit.setText(", ".join(entry.ids))
        self.module_edit.setText(entry.module)
        self.text_edit.setPlainText(entry.text)
        self._last_template = ""
        self._enter_edit()
        return True

    def _enter_edit(self) -> None:
        self._set_edit_error("")
        self._edit_baseline = self._edit_values()
        self.detail_stack.setCurrentIndex(self.PAGE_EDIT)
        self._update_title_and_header()
        self.title_edit.setFocus()
        self.title_edit.selectAll()

    def _edit_values(self) -> tuple[str, str, str, str, str]:
        return (
            str(self.type_combo.currentData()),
            self.title_edit.text(),
            self.ids_edit.text(),
            self.module_edit.text(),
            self.text_edit.toPlainText(),
        )

    @property
    def edit_dirty(self) -> bool:
        return self.editing and self._edit_values() != self._edit_baseline

    @Slot(int)
    def _edit_type_changed(self, _index: int) -> None:
        if not self.editing:
            return
        template = _OUTLINES.get(str(self.type_combo.currentData()), "")
        current = self.text_edit.toPlainText()
        if not current.strip() or current == self._last_template:
            self.text_edit.setPlainText(template)
        self._last_template = template

    @Slot()
    def save_edit(self) -> bool:
        if not self.editing:
            return False
        project = self._edit_project
        if project is None:
            self._set_edit_error(self.language.tr("journal.placeholder.no_project"))
            return False
        tag = str(self.type_combo.currentData())
        text = self.text_edit.toPlainText()
        if text.strip() == _OUTLINES.get(tag, "").strip():
            text = ""
        values = dict(
            tag=tag,
            title=self.title_edit.text(),
            text=text,
            ids=parse_related_ids(self.ids_edit.text()),
            module=self.module_edit.text(),
        )
        try:
            if self._editing is None:
                saved = self.journal.add(project, author=self.journal.author, **values)
            else:
                saved = self.journal.update(project, self._editing, **values)
        except JournalConflictError as exc:
            # While the other change stands, saving again fails the same way, so
            # say how to keep the work. One sentence per line: a shown message box
            # has its text translated line by line.
            QMessageBox.warning(
                self,
                self.language.tr("journal.title"),
                f"{exc}\n{self.language.tr('journal.conflict.way_out')}",
            )
            # Keep the editor and the user's draft; the stale list is refreshed
            # once the edit session ends (cancel or a later successful save).
            self._reload_deferred = True
            return False
        except JournalError as exc:
            self._set_edit_error(str(exc))
            return False
        self._leave_edit(reload=True, select_id=saved.id)
        self.entrySaved.emit(saved.id)
        return True

    @Slot()
    def cancel_edit(self) -> bool:
        if not self.editing:
            return False
        if not self._confirm_discard():
            return False
        self._leave_edit(reload=self._reload_deferred)
        return True

    def _leave_edit(self, *, reload: bool = False, select_id: str | None = None) -> None:
        self._editing = None
        self._edit_project = None
        self._edit_baseline = None
        self._set_edit_error("")
        self.detail_stack.setCurrentIndex(self.PAGE_PLACEHOLDER)
        if reload or self._reload_deferred:
            self.reload()
        if select_id is not None and not self.select_entry(select_id):
            # The filter hides what was just saved: show it, or it looks lost.
            self.search_edit.clear()
            self.type_filter.setCurrentIndex(self.type_filter.findData(self.FILTER_ALL))
            self.select_entry(select_id)
        self._update_title_and_header()
        self._show_selected()

    def _confirm_discard(self) -> bool:
        if not self.edit_dirty:
            return True
        answer = QMessageBox.question(
            self,
            self.language.tr("journal.title"),
            self.language.tr("journal.discard"),
            QMessageBox.StandardButton.Discard | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        )
        return answer == QMessageBox.StandardButton.Discard

    def _set_edit_error(self, message: str) -> None:
        self.edit_error_label.setText(message)
        self.edit_error_label.setVisible(bool(message))

    @Slot()
    def delete_selected(self) -> bool:
        entry = self.selected_entry()
        if entry is None or entry.auto or self._project is None:
            return False
        answer = QMessageBox.question(
            self,
            self.language.tr("journal.delete"),
            self.language.tr("journal.delete.confirm", title=entry.title),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return False
        try:
            self.journal.delete(self._project, entry)
        except JournalError as exc:
            QMessageBox.warning(self, self.language.tr("journal.title"), str(exc))
        self.reload()
        return True

    # ------------------------------------------------------------ entrances
    def present(self) -> None:
        """Show the window in front and refresh it."""

        if not self.isVisible():
            self.show()
        if self.isMinimized():
            self.showNormal()
        self.raise_()
        self.activateWindow()
        self.reload()

    def write_about(self, ids: Iterable[str] = (), module: str = "") -> bool:
        """Open the window with a new entry about the given items."""

        self.present()
        return self.start_new_entry(tag="issue" if ids else "note", ids=ids, module=module)

    def context_changed(self) -> None:
        """The main window switched or refreshed its project."""

        if self.isVisible():
            self.reload()
        else:
            self._reload_deferred = False
            self._project = self._project_provider()

    # --------------------------------------------------------------- author
    @Slot()
    def _author_edited(self) -> None:
        text = self.author_edit.text().strip()
        if text == self.journal.author:
            return
        self.journal.author = text
        self.settings.setValue(JOURNAL_AUTHOR_KEY, text)
        self.author_edit.setText(self.journal.author)

    # ----------------------------------------------------------------- misc
    @Slot()
    def _focus_search(self) -> None:
        self.search_edit.setFocus()
        self.search_edit.selectAll()

    @Slot()
    def _escape_pressed(self) -> None:
        if self.editing:
            self.cancel_edit()
        elif self.search_edit.hasFocus() and self.search_edit.text():
            self.search_edit.clear()

    def _restore_geometry(self) -> None:
        geometry = self.settings.value(JOURNAL_GEOMETRY_KEY)
        if geometry is not None:
            try:
                self.restoreGeometry(geometry)
            except TypeError:
                pass

    def eventFilter(self, watched, event: QEvent) -> bool:  # noqa: N802 - Qt override
        # Another width wraps the comments differently.
        if event.type() == QEvent.Type.Resize and watched is self.comments_area.viewport():
            self._fit_comments()
        return super().eventFilter(watched, event)

    def event(self, event: QEvent) -> bool:  # noqa: D401 - Qt override
        if event.type() == QEvent.Type.WindowActivate and not self.editing:
            self._reload_if_changed()
        return super().event(event)

    def closeEvent(self, event: QCloseEvent) -> None:  # noqa: N802
        if self.editing and not self._confirm_discard():
            event.ignore()
            return
        if self.editing:
            self._leave_edit()
        self.settings.setValue(JOURNAL_GEOMETRY_KEY, self.saveGeometry())
        super().closeEvent(event)

    def shutdown(self) -> None:
        """Close for good when the main window closes (no prompt)."""

        self._editing = None
        self._edit_baseline = None
        self.detail_stack.setCurrentIndex(self.PAGE_PLACEHOLDER)
        self.language.unregister_root(self)
        self.close()


__all__ = [
    "JOURNAL_AUTHOR_KEY",
    "JournalEntryDelegate",
    "JournalListModel",
    "QtJournalWindow",
    "parse_related_ids",
    "tag_label",
]
