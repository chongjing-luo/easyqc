"""The documentation window: navigation on the left, the page on the right.

The pages are the Markdown files that ship with EasyQC (``core/manual.py``).
Qt turns Markdown into a document; ``ManualBrowser`` then gives headings,
tables, code and pictures the look of the rest of the application, because Qt's
Markdown import only knows its own defaults.

Links between pages stay in the window. Web links, and links to files that are
not part of the manual, open in the system browser.
"""

from __future__ import annotations

from PySide6.QtCore import QEvent, QPoint, QSettings, QSignalBlocker, QSize, Qt, QTimer, QUrl, Signal, Slot
from PySide6.QtGui import (
    QAction,
    QBrush,
    QCloseEvent,
    QColor,
    QDesktopServices,
    QFont,
    QImage,
    QKeySequence,
    QPainter,
    QTextBlockFormat,
    QTextCharFormat,
    QTextCursor,
    QTextDocument,
    QTextFormat,
    QTextFrameFormat,
    QTextTable,
)
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QPushButton,
    QSplitter,
    QTextBrowser,
    QTextEdit,
    QToolButton,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from core.manual import (
    FEEDBACK_URL,
    FRONT_PAGES,
    REPOSITORY_URL,
    Manual,
    ManualError,
    ManualGroup,
    ManualPage,
    ManualSection,
    is_manual_page,
)
from gui_qt.brand import application_icon
from gui_qt.i18n import (
    LanguageController,
    get_or_create_language_controller,
    protect_user_text,
)
from gui_qt.icons import glyph_icon
from gui_qt.manual_code import (
    BUTTON_SPACE,
    CODE_PADDING,
    INLINE_CODE,
    CodeCopier,
    is_code,
)
from gui_qt.theme import PALETTE, code_font, set_button_role, tool_icon

MANUAL_GEOMETRY_KEY = "manual/geometry"
# Lines longer than this are hard to follow; a wider window gets white margins.
READING_WIDTH = 860
PAGE_MARGIN = 28
# Pixels of the width that the text leaves unused. Qt rounds the width of every
# column of a table up to whole pixels, so a table that fills the text can reach
# a pixel past it; the unused pixel keeps it inside the browser.
PAGE_SLACK = 1

_PAGE_ROLE = Qt.ItemDataRole.UserRole
_SLUG_ROLE = Qt.ItemDataRole.UserRole + 1
# Sizes relative to the body text, for heading levels 1 to 3 and below.
_HEADING_SCALE = {1: 1.75, 2: 1.35, 3: 1.12}


class ManualBrowser(QTextBrowser):
    """Shows one page of the manual at a time and keeps a reading history."""

    pageShown = Signal(str, str)
    sectionReached = Signal()

    def __init__(self, manual: Manual, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.manual = manual
        self.setObjectName("manualBrowser")
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setOpenLinks(False)
        self.setLineWrapMode(QTextEdit.LineWrapMode.FixedPixelWidth)
        self._images: dict[str, QImage] = {}
        self._headings: list[tuple[int, str]] = []
        self._words: tuple[str, ...] = ()
        # The page being shown. ``source()`` still names the page before it
        # while Qt loads a new one and announces it.
        self.path = ""
        self.section = ""  # the heading at the top of the visible page
        self._loaded = False
        # The heading that was asked for, and where the page stood then: near
        # the end of a page a heading cannot be scrolled up to the top.
        self._aim = ("", -1)
        self._pressed = QPoint()
        self.copier = CodeCopier(self, PAGE_MARGIN)
        self.verticalScrollBar().valueChanged.connect(self._place_copy_buttons)
        self.document().documentLayout().documentSizeChanged.connect(
            self._place_copy_buttons
        )
        self.anchorClicked.connect(self.follow)
        self.sourceChanged.connect(self._source_changed)
        self.verticalScrollBar().valueChanged.connect(self._scrolled)

    # ------------------------------------------------------------ navigation
    def page_url(self, path: str, slug: str = "") -> QUrl:
        url = QUrl.fromLocalFile(str(self.manual.root / path))
        if slug:
            url.setFragment(slug)
        return url

    def page_path(self, url: QUrl) -> str:
        """Return the path below the root that ``url`` names, or nothing."""

        if not url.isLocalFile():
            return ""
        root = self.page_url("").toLocalFile().rstrip("/") + "/"
        name = url.toLocalFile()
        return name[len(root):] if name.startswith(root) else ""

    def show_page(self, path: str, slug: str = "", words: tuple[str, ...] = ()) -> None:
        """Show a page at a heading, with ``words`` marked."""

        self._words = words
        self.setSource(self.page_url(path, slug))
        self._mark_words()
        self._aim_at(slug)

    @Slot(QUrl)
    def follow(self, url: QUrl) -> None:
        """Open a clicked link here or in the system browser."""

        path = self.page_path(url)
        if path and is_manual_page(path):
            self.show_page(path, url.fragment(QUrl.ComponentFormattingOption.FullyDecoded))
            return
        if path:
            url = QUrl(f"{REPOSITORY_URL}/blob/main/{path}")
        elif url.scheme() not in {"http", "https", "mailto"}:
            return
        QDesktopServices.openUrl(url)

    # --------------------------------------------------------------- loading
    def loadResource(self, kind: int, url: QUrl):  # noqa: N802 - Qt override
        if kind == QTextDocument.ResourceType.MarkdownResource:
            self._loaded = True
            self.copier.clear()
            self.path = self.page_path(url)
            try:
                return self.manual.text(self.path)
            except ManualError as error:
                return f"# {error}"
        if kind == QTextDocument.ResourceType.ImageResource:
            return self._fitted_image(self.page_path(self.page_url(self.path).resolved(url)))
        return None

    def _fitted_image(self, path: str) -> QImage:
        """Return a picture no wider than the text, scaled smoothly."""

        image = self._images.get(path)
        if image is None:
            image = QImage(str(self.manual.root / path))
            if image.isNull():
                return image
            self._images[path] = image
        ratio = self.devicePixelRatioF()
        space = self.lineWrapColumnOrWidth() - 2 * PAGE_MARGIN
        if space <= 0:
            return image
        if image.width() <= space:
            # Shown as it is: one pixel of the picture for one of the screen,
            # whatever the scale of the screen.
            ratio = 1.0
        else:
            # Narrowed to the text. Its pixels are counted in the scale of the
            # screen, so that it fills the text and stays sharp there.
            image = image.scaledToWidth(
                int(space * ratio), Qt.TransformationMode.SmoothTransformation
            )
        # The copy keeps the ratio away from the stored original.
        image = QImage(image)
        image.setDevicePixelRatio(ratio)
        return image

    @Slot(QUrl)
    def _source_changed(self, url: QUrl) -> None:
        if self._loaded:
            self._loaded = False
            self.section = ""
            # Unseen by the browser, which loads a changed page anew for every
            # jump within it.
            with QSignalBlocker(self), QSignalBlocker(self.document()):
                self._style_document()
        slug = url.fragment(QUrl.ComponentFormattingOption.FullyDecoded)
        if slug:
            # The heading only received its name just now.
            self.scrollToAnchor(slug)
        self._mark_words()
        self.pageShown.emit(self.path, slug)
        self._aim_at(slug)

    def _aim_at(self, slug: str) -> None:
        """Report ``slug`` as the place being read until the page is scrolled."""

        value = self.verticalScrollBar().value()
        known = any(name == slug for _position, name in self._headings)
        self._aim = (slug if known else "", value)
        self._scrolled(value)

    # ------------------------------------------------------------ appearance
    def _style_document(self) -> None:
        document = self.document()
        document.setDocumentMargin(PAGE_MARGIN)
        self._headings = []
        try:
            sections = [section.slug for section in self.manual.sections(self.path)]
        except ManualError:
            sections = []  # the page says that it cannot be read
        cursor = QTextCursor(document)
        cursor.beginEditBlock()
        self._style_tables(document.rootFrame())
        block = document.begin()
        while block.isValid():
            level = block.blockFormat().headingLevel()
            slug = ""
            if level and len(self._headings) < len(sections):
                slug = sections[len(self._headings)]
                self._headings.append((block.position(), slug))
            self._style_block(block, level, slug)
            block = block.next()
        cursor.endEditBlock()
        self.copier.rebuild()
        self._keep_tables_inside()

    def _style_block(self, block, level: int, slug: str) -> None:
        cursor = QTextCursor(block)
        cursor.movePosition(
            QTextCursor.MoveOperation.EndOfBlock, QTextCursor.MoveMode.KeepAnchor
        )
        shape = QTextBlockFormat()
        letters = QTextCharFormat()
        body = max(self.fontInfo().pixelSize(), 13)
        code = is_code(block)
        if level:
            size = round(body * _HEADING_SCALE.get(level, 1.0))
            shape.setTopMargin(0 if level == 1 else size * 1.3)
            shape.setBottomMargin(size * 0.5)
            letters.setFontPointSize(self._points(size))
            letters.setFontWeight(QFont.Weight.DemiBold)
            letters.setForeground(QColor(PALETTE["text"]))
            if slug:
                letters.setAnchor(True)
                letters.setAnchorNames([slug])
        elif code:
            first = not is_code(block.previous())
            last = not is_code(block.next())
            # The background is drawn behind the whole block, see paintEvent.
            shape.setNonBreakableLines(False)
            shape.setLeftMargin(CODE_PADDING)
            shape.setRightMargin(CODE_PADDING + (BUTTON_SPACE if first else 0))
            shape.setTopMargin(4 + CODE_PADDING if first else 0)
            shape.setBottomMargin(14 + CODE_PADDING if last else 0)
            shape.setLineHeight(
                130, QTextBlockFormat.LineHeightTypes.ProportionalHeight.value
            )
            letters.setFontFamilies(code_font().families())
            letters.setFontPointSize(self._points(max(body - 1, 12)))
        elif cursor.currentTable() is not None:
            shape.setTopMargin(0)
            shape.setBottomMargin(0)
        elif "\ufffc" in block.text():  # a picture
            shape.setTopMargin(6)
            shape.setBottomMargin(14)
        else:
            in_list = block.textList() is not None
            shape.setTopMargin(0)
            shape.setBottomMargin(4 if in_list else 10)
            shape.setLineHeight(
                140, QTextBlockFormat.LineHeightTypes.ProportionalHeight.value
            )
            if block.blockFormat().intProperty(QTextFormat.Property.BlockQuoteLevel):
                shape.setBackground(QColor(PALETTE["primary_soft"]))
                shape.setLeftMargin(12)
                shape.setRightMargin(12)
        cursor.mergeBlockFormat(shape)
        if not letters.isEmpty():
            cursor.mergeCharFormat(letters)
        if not code:
            self._style_inline(block, body)

    def _points(self, pixels: float) -> float:
        """Text sizes of a document are kept in points."""

        return pixels * 72 / self.logicalDpiY()

    def _style_inline(self, block, body: int) -> None:
        """Tint short code and links inside running text."""

        spans = []
        iterator = block.begin()
        while not iterator.atEnd():
            fragment = iterator.fragment()
            spans.append((fragment.position(), fragment.length(), fragment.charFormat()))
            iterator += 1
        for position, length, given in spans:
            cursor = QTextCursor(self.document())
            cursor.setPosition(position)
            cursor.setPosition(position + length, QTextCursor.MoveMode.KeepAnchor)
            if given.hasProperty(QTextFormat.Property.FontSizeAdjustment):
                # Qt's own heading size would win over the one set above, and
                # merging a format cannot take a property away.
                given.clearProperty(QTextFormat.Property.FontSizeAdjustment)
                cursor.setCharFormat(given)
            wanted = QTextCharFormat()
            if given.fontFixedPitch() or _is_fixed(given):
                wanted.setFontFamilies(code_font().families())
                wanted.setBackground(QColor(PALETTE["surface_sunken"]))
                wanted.setProperty(INLINE_CODE, True)
                if not block.blockFormat().headingLevel():
                    wanted.setFontPointSize(self._points(max(body - 1, 12)))
            if given.isAnchor() and given.anchorHref():
                wanted.setForeground(QColor(PALETTE["primary"]))
                wanted.setFontUnderline(False)
            if not wanted.isEmpty():
                cursor.mergeCharFormat(wanted)

    def _style_tables(self, frame) -> None:
        for child in frame.childFrames():
            if isinstance(child, QTextTable):
                shape = child.format()
                shape.setBorder(1)
                shape.setBorderStyle(QTextFrameFormat.BorderStyle.BorderStyle_Solid)
                shape.setBorderBrush(QBrush(QColor(PALETTE["border"])))
                shape.setBorderCollapse(True)
                shape.setCellSpacing(0)
                shape.setCellPadding(7)
                shape.setTopMargin(4)
                shape.setBottomMargin(14)
                child.setFormat(shape)
                for column in range(child.columns()):
                    cell = child.cellAt(0, column)
                    header = cell.format()
                    header.setBackground(QColor(PALETTE["surface_subtle"]))
                    header.setFontWeight(QFont.Weight.DemiBold)
                    cell.setFormat(header)
            self._style_tables(child)

    def _mark_words(self) -> None:
        marks = []
        for word in self._words:
            cursor = QTextCursor(self.document())
            while True:
                cursor = self.document().find(word, cursor)
                if cursor.isNull():
                    break
                mark = QTextEdit.ExtraSelection()
                mark.cursor = cursor
                mark.format.setBackground(QColor("#FFE8A3"))
                marks.append(mark)
        self.setExtraSelections(marks)

    # -------------------------------------------------------------- geometry
    def resizeEvent(self, event) -> None:  # noqa: N802 - Qt override
        space = event.size().width() - PAGE_SLACK
        width = max(200, min(space, READING_WIDTH + 2 * PAGE_MARGIN))
        if width != self.lineWrapColumnOrWidth():
            self.setLineWrapColumnOrWidth(width)
            self._refit_images()
            self._keep_tables_inside()
        super().resizeEvent(event)
        self.copier.place()

    # ----------------------------------------------------------- copying code
    @Slot()
    def _place_copy_buttons(self) -> None:
        self.copier.place()

    def paintEvent(self, event) -> None:  # noqa: N802 - Qt override
        painter = QPainter(self.viewport())
        self.copier.paint(painter)
        painter.end()
        super().paintEvent(event)

    def mousePressEvent(self, event) -> None:  # noqa: N802 - Qt override
        self._pressed = event.position().toPoint()
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:  # noqa: N802 - Qt override
        super().mouseMoveEvent(event)
        if not event.buttons():
            self.copier.hover(event.position().toPoint())

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802 - Qt override
        super().mouseReleaseEvent(event)
        point = event.position().toPoint()
        if (
            event.button() == Qt.MouseButton.LeftButton
            and point == self._pressed
            and not self.textCursor().hasSelection()
        ):
            self.copier.click(point)

    def viewportEvent(self, event) -> bool:  # noqa: N802 - Qt override
        if event.type() == QEvent.Type.ToolTip and self.copier.explain(event):
            return True
        return super().viewportEvent(event)

    def _refit_images(self) -> None:
        document = self.document()
        names = set()
        block = document.begin()
        while block.isValid():
            iterator = block.begin()
            while not iterator.atEnd():
                image = iterator.fragment().charFormat().toImageFormat()
                if image.isValid():
                    names.add(image.name())
                iterator += 1
            block = block.next()
        for name in names:
            url = QUrl(name)
            picture = self.loadResource(QTextDocument.ResourceType.ImageResource, url)
            document.addResource(QTextDocument.ResourceType.ImageResource, url, picture)
            document.addResource(
                QTextDocument.ResourceType.ImageResource,
                self.page_url(self.path).resolved(url),
                picture,
            )
        if names:
            document.markContentsDirty(0, document.characterCount())

    def _beyond_the_viewport(self) -> float:
        """How far the page reaches past the viewport; 0 or less when it fits."""
        return self.document().documentLayout().documentSize().width() - self.viewport().width()

    def _keep_tables_inside(self) -> None:
        """Narrow the tables when the page is wider than the viewport.

        Besides the pixel the text leaves unused (``PAGE_SLACK``), the columns
        of a table can take a pixel or two more, depending on the font and on
        the width. The tables then give up a pixel at a time until the page fits.
        """

        document = self.document()
        tables = list(_tables_in(document.rootFrame()))
        was = [table.format() for table in tables]
        for _ in range(3):
            if self._beyond_the_viewport() <= 0:
                return
            if not tables:
                return
            for table in tables:
                shape = table.format()
                shape.setRightMargin(shape.rightMargin() + 1)
                table.setFormat(shape)
            document.markContentsDirty(0, document.characterCount())
        if self._beyond_the_viewport() > 0:
            # Something else is wider than the viewport; the tables were not.
            for table, shape in zip(tables, was):
                table.setFormat(shape)
            document.markContentsDirty(0, document.characterCount())

    @Slot(int)
    def _scrolled(self, value: int) -> None:
        """Report the heading whose text is being read.

        That is the one that was asked for, or after scrolling the one at the
        top of the window; at the end of a page it is the last one.
        """

        aimed, stood = self._aim
        end = self.verticalScrollBar().maximum()
        reached = ""
        if aimed and value == stood:
            reached = aimed
        elif 0 < end <= value and self._headings:
            reached = self._headings[-1][1]
        else:
            layout = self.document().documentLayout()
            for position, slug in self._headings:
                block = self.document().findBlock(position)
                if layout.blockBoundingRect(block).top() > value + 40:
                    break
                reached = slug
        if reached != self.section:
            self.section = reached
            self.sectionReached.emit()


def _is_fixed(given: QTextCharFormat) -> bool:
    families = given.fontFamilies()
    return bool(families) and "mono" in " ".join(families).casefold()


def _same_page(path: str) -> str:
    """One name for a page in every language."""

    return "introduction" if path in FRONT_PAGES.values() else path.rpartition("/")[2]


def _tables_in(frame):
    """The tables of a frame, also those inside other frames."""

    for child in frame.childFrames():
        if isinstance(child, QTextTable):
            yield child
        else:
            yield from _tables_in(child)


class QtManualWindow(QMainWindow):
    """Read the documentation without leaving EasyQC."""

    def __init__(
        self,
        *,
        manual: Manual | None = None,
        language: LanguageController | None = None,
        settings: QSettings | None = None,
    ) -> None:
        super().__init__(None)
        self.manual = manual or Manual()
        self.language = language or get_or_create_language_controller()
        self.settings = settings if settings is not None else QSettings()
        self._groups: tuple[ManualGroup, ...] = ()
        # What the reader folded and unfolded, by position of the group and by
        # page. Only the reader changes it: moving through the pages does not.
        self._folded_groups: set[int] = set()
        self._unfolded_pages: set[str] = set()
        self._filling = False
        self.setObjectName("qtManualWindow")
        self.setWindowIcon(application_icon())
        self._build_ui()
        geometry = self.settings.value(MANUAL_GEOMETRY_KEY)
        if geometry:
            self.restoreGeometry(geometry)
        self.language.languageChanged.connect(self.retranslate_ui)
        self.language.register_root(self)
        self.retranslate_ui()
        self.browser.setFocus()

    # ----------------------------------------------------------------- build
    def _build_ui(self) -> None:
        self.splitter = QSplitter(Qt.Orientation.Horizontal, self)
        self.splitter.setObjectName("manualSplitter")
        self.splitter.setChildrenCollapsible(False)
        self.splitter.setHandleWidth(1)
        self.splitter.addWidget(self._build_navigation())
        self.splitter.addWidget(self._build_page())
        self.splitter.setStretchFactor(0, 0)
        self.splitter.setStretchFactor(1, 1)
        self.splitter.setSizes([286, 914])
        self.setCentralWidget(self.splitter)

        self.find_action = QAction(self)
        self.find_action.setShortcut(QKeySequence.StandardKey.Find)
        self.find_action.triggered.connect(self._focus_search)
        self.addAction(self.find_action)
        self.escape_action = QAction(self)
        self.escape_action.setShortcut(QKeySequence(Qt.Key.Key_Escape))
        self.escape_action.triggered.connect(self._clear_search)
        self.addAction(self.escape_action)

        self._search_timer = QTimer(self)
        self._search_timer.setSingleShot(True)
        self._search_timer.setInterval(150)
        self._search_timer.timeout.connect(self._fill_navigation)
        self.resize(1200, 800)

    def _build_navigation(self) -> QWidget:
        panel = self.navigation_panel = QFrame(self)
        panel.setObjectName("manualNavigation")
        panel.setMinimumWidth(220)
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(12, 14, 12, 12)
        layout.setSpacing(10)

        self.search_edit = QLineEdit(panel)
        self.search_edit.setObjectName("manualSearch")
        self.search_edit.setClearButtonEnabled(True)
        protect_user_text(self.search_edit, "text")
        self.search_edit.textChanged.connect(self._search_changed)
        self.search_edit.returnPressed.connect(self._open_first_match)
        search_row = QHBoxLayout()
        search_row.setSpacing(6)
        search_row.addWidget(self.search_edit, 1)
        self.fold_button = self._bar_button(panel, "unfold")
        self.fold_button.clicked.connect(self.toggle_all_chapters)
        search_row.addWidget(self.fold_button)
        layout.addLayout(search_row)

        self.tree = QTreeWidget(panel)
        self.tree.setObjectName("manualTree")
        self.tree.setHeaderHidden(True)
        self.tree.setIndentation(18)
        self.tree.setExpandsOnDoubleClick(False)
        self.tree.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.tree.setTextElideMode(Qt.TextElideMode.ElideRight)
        protect_user_text(self.tree, "items")
        self.tree.itemClicked.connect(self._open_item)
        self.tree.itemActivated.connect(self._activate_item)
        self.tree.itemExpanded.connect(self._remember_fold)
        self.tree.itemCollapsed.connect(self._remember_fold)
        layout.addWidget(self.tree, 1)

        self.feedback_button = QPushButton("", panel)
        self.feedback_button.setObjectName("manualFeedback")
        set_button_role(self.feedback_button, "soft")
        self.feedback_button.setIcon(
            glyph_icon("open-external", PALETTE["primary"], size=16)
        )
        self.feedback_button.clicked.connect(self.open_feedback)
        layout.addWidget(self.feedback_button)
        return panel

    def _build_page(self) -> QWidget:
        page = QWidget(self)
        page.setObjectName("manualPage")
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        bar = QFrame(page)
        bar.setObjectName("manualBar")
        row = QHBoxLayout(bar)
        row.setContentsMargins(PAGE_MARGIN - 8, 8, PAGE_MARGIN, 8)
        row.setSpacing(4)
        self.navigation_button = self._bar_button(bar, "panel-close")
        self.navigation_button.clicked.connect(self.toggle_navigation)
        row.addWidget(self.navigation_button)
        self.back_button = self._bar_button(bar, "chevron-left")
        self.forward_button = self._bar_button(bar, "chevron-right")
        self.back_button.setEnabled(False)
        self.forward_button.setEnabled(False)
        row.addWidget(self.back_button)
        row.addWidget(self.forward_button)
        self.place_label = QLabel("", bar)
        self.place_label.setObjectName("manualPlace")
        self.place_label.setProperty("role", "secondary")
        protect_user_text(self.place_label, "text")
        row.addSpacing(6)
        row.addWidget(self.place_label, 1)
        layout.addWidget(bar)

        self.browser = ManualBrowser(self.manual, page)
        protect_user_text(self.browser, "text")
        self.browser.pageShown.connect(self._page_shown)
        self.browser.sectionReached.connect(self._select_place)
        self.back_button.clicked.connect(self.browser.backward)
        self.forward_button.clicked.connect(self.browser.forward)
        self.browser.backwardAvailable.connect(self.back_button.setEnabled)
        self.browser.forwardAvailable.connect(self.forward_button.setEnabled)
        layout.addWidget(self.browser, 1)
        return page

    def _bar_button(self, parent: QWidget, glyph: str) -> QToolButton:
        button = QToolButton(parent)
        button.setObjectName("manualBarButton")
        button.setAutoRaise(True)
        button.setIcon(tool_icon(glyph))
        button.setIconSize(QSize(16, 16))
        button.setFixedSize(30, 28)
        return button

    # ------------------------------------------------------------ navigation
    def pages(self) -> tuple[ManualPage, ...]:
        return tuple(page for group in self._groups for page in group.pages)

    def _sections(self, path: str) -> tuple[ManualSection, ...]:
        """The sections of a page; none for a page that cannot be read."""

        try:
            return self.manual.sections(path)
        except ManualError:
            return ()

    @property
    def query(self) -> str:
        return self.search_edit.text().strip()

    @Slot()
    def _fill_navigation(self) -> None:
        """Show the contents, or the sections that match the search."""

        self._search_timer.stop()
        self._filling = True
        try:
            self.tree.clear()
            if self.query:
                self._fill_matches()
            else:
                self._fill_contents()
        finally:
            self._filling = False
        self.fold_button.setEnabled(not self.query)
        self._select_place()

    def _fill_contents(self) -> None:
        for number, group in enumerate(self._groups):
            heading = self._group_item(group.title)
            for page in group.pages:
                item = self._page_item(heading, page.title, page.path)
                for section in self._sections(page.path):
                    if section.level == 2:
                        self._page_item(item, section.title, page.path, section.slug)
                item.setExpanded(_same_page(page.path) in self._unfolded_pages)
            heading.setExpanded(number not in self._folded_groups)

    def _fill_matches(self) -> None:
        readable = [page for page in self.pages() if self._sections(page.path)]
        found = self.manual.search(readable, self.query)
        if not found:
            self._group_item(self.language.tr("manual.search.none"))
            return
        groups: dict[str, QTreeWidgetItem] = {}
        for match in found:
            path = match.page.path
            if path not in groups:
                groups[path] = self._group_item(match.page.title)
            item = self._page_item(
                groups[path], match.section.title, path, match.section.slug
            )
            item.setToolTip(0, match.excerpt or match.section.title)
        self.tree.expandAll()

    def _group_item(self, title: str) -> QTreeWidgetItem:
        item = QTreeWidgetItem(self.tree, [title])
        item.setFlags(Qt.ItemFlag.ItemIsEnabled)
        font = self.tree.font()
        font.setWeight(QFont.Weight.DemiBold)
        item.setFont(0, font)
        item.setForeground(0, QColor(PALETTE["text_secondary"]))
        return item

    def _page_item(
        self, parent: QTreeWidgetItem, title: str, path: str, slug: str = ""
    ) -> QTreeWidgetItem:
        item = QTreeWidgetItem(parent, [title])
        item.setData(0, _PAGE_ROLE, path)
        item.setData(0, _SLUG_ROLE, slug)
        item.setToolTip(0, title)
        return item

    @Slot(QTreeWidgetItem, int)
    def _open_item(self, item: QTreeWidgetItem, _column: int = 0) -> None:
        path = item.data(0, _PAGE_ROLE)
        if not path:
            item.setExpanded(not item.isExpanded())
        else:
            words = tuple(self.query.split())
            self.browser.show_page(path, item.data(0, _SLUG_ROLE) or "", words)
            if not item.data(0, _SLUG_ROLE):
                self.browser.verticalScrollBar().setValue(0)

    @Slot(QTreeWidgetItem, int)
    def _activate_item(self, item: QTreeWidgetItem, _column: int = 0) -> None:
        """Open a page with Enter; some desktops send this for a click too."""

        if item.data(0, _PAGE_ROLE):
            self._open_item(item)

    @Slot()
    def _open_first_match(self) -> None:
        self._fill_navigation()
        group = self.tree.topLevelItem(0)
        if self.query and group is not None and group.childCount():
            self.tree.setCurrentItem(group.child(0))
            self._open_item(group.child(0))

    @Slot(str)
    def _search_changed(self, _text: str) -> None:
        self._search_timer.start()

    @Slot()
    def _focus_search(self) -> None:
        if self.navigation_panel.isHidden():
            self.toggle_navigation()
        self.search_edit.setFocus()
        self.search_edit.selectAll()

    @Slot()
    def _clear_search(self) -> None:
        self.search_edit.clear()
        self._fill_navigation()

    def _page_items(self) -> list[QTreeWidgetItem]:
        return [
            group.child(row)
            for group in map(self.tree.topLevelItem, range(self.tree.topLevelItemCount()))
            for row in range(group.childCount())
        ]

    @Slot(QTreeWidgetItem)
    def _remember_fold(self, item: QTreeWidgetItem) -> None:
        if self._filling or self.query:
            return
        path = item.data(0, _PAGE_ROLE)
        if path:
            chosen, key, listed = self._unfolded_pages, _same_page(path), item.isExpanded()
        else:
            key = self.tree.indexOfTopLevelItem(item)
            chosen, listed = self._folded_groups, not item.isExpanded()
        (chosen.add if listed else chosen.discard)(key)
        self._show_fold_button()
        self._select_place()

    @Slot()
    def toggle_all_chapters(self) -> None:
        """Unfold every chapter, or fold them when any is unfolded."""

        unfold = not self._unfolded_pages
        if unfold:
            self._folded_groups.clear()
        self._unfolded_pages = (
            {_same_page(page.path) for page in self.pages()} if unfold else set()
        )
        self._fill_navigation()
        self._show_fold_button()

    @Slot()
    def toggle_navigation(self) -> None:
        """Hide the navigation, for a wider page, or bring it back."""

        self.navigation_panel.setVisible(self.navigation_panel.isHidden())
        self._show_navigation_button()

    def _show_fold_button(self) -> None:
        folds = bool(self._unfolded_pages)
        self.fold_button.setIcon(tool_icon("fold" if folds else "unfold"))
        text = self.language.tr("manual.fold" if folds else "manual.unfold")
        self.fold_button.setToolTip(text)
        self.fold_button.setAccessibleName(text)

    def _show_navigation_button(self) -> None:
        hidden = self.navigation_panel.isHidden()
        self.navigation_button.setIcon(tool_icon("panel-open" if hidden else "panel-close"))
        text = self.language.tr(
            "manual.navigation.show" if hidden else "manual.navigation.hide"
        )
        self.navigation_button.setToolTip(text)
        self.navigation_button.setAccessibleName(text)

    @Slot()
    def _select_place(self) -> None:
        """Mark what is being read by the closest entry that is in sight.

        Nothing is unfolded for it: in a folded chapter the chapter is marked,
        in a folded group the group.
        """

        if self.query:
            return
        path = self.browser.path
        page = next(
            (item for item in self._page_items() if item.data(0, _PAGE_ROLE) == path), None
        )
        if page is None:
            self.tree.setCurrentItem(None)
            return
        wanted = page
        if not page.parent().isExpanded():
            wanted = page.parent()
        elif page.isExpanded():
            for row in range(page.childCount()):
                if page.child(row).data(0, _SLUG_ROLE) == self._chapter_section():
                    wanted = page.child(row)
        self.tree.setCurrentItem(wanted)
        first = self.tree.topLevelItem(0)
        if first is not None and first.child(0) is wanted:
            self.tree.scrollToTop()  # brings the heading of the group along
        else:
            self.tree.scrollToItem(wanted)

    def _chapter_section(self) -> str:
        """The numbered section around the heading at the top of the page."""

        found = ""
        for section in self._sections(self.browser.path):
            if section.level == 2:
                found = section.slug
            if section.slug == self.browser.section:
                return found
        return ""

    @Slot(str, str)
    def _page_shown(self, path: str, _slug: str) -> None:
        # A page outside the navigation is named by its own heading.
        sections = self._sections(path)
        place = sections[0].title if sections else path
        for group in self._groups:
            for page in group.pages:
                if page.path == path:
                    place = f"{group.title}  ›  {page.title}"
        self.place_label.setText(place)
        self._select_place()

    # ------------------------------------------------------------ life cycle
    @Slot()
    def open_feedback(self) -> None:
        """Open the page where problems and ideas are reported."""

        QDesktopServices.openUrl(QUrl(FEEDBACK_URL))

    @Slot()
    def retranslate_ui(self) -> None:
        self.setWindowTitle(self.language.tr("manual.title"))
        self.search_edit.setPlaceholderText(self.language.tr("manual.search"))
        self._show_fold_button()
        self._show_navigation_button()
        self.browser.copier.set_texts(
            self.language.tr("manual.copy"),
            self.language.tr("manual.copied"),
            self.language.tr("manual.copy.click"),
        )
        self.feedback_button.setText(self.language.tr("manual.feedback"))
        self.feedback_button.setToolTip(self.language.tr("manual.feedback.tooltip"))
        for button, key in (
            (self.back_button, "manual.back"),
            (self.forward_button, "manual.forward"),
        ):
            button.setToolTip(self.language.tr(key))
            button.setAccessibleName(self.language.tr(key))
        language = self.language.language
        try:
            self._groups = self.manual.contents(language)
        except ManualError as error:
            self._groups = ()
            self.place_label.setText(str(error))
            return
        current = self.browser.path or self.pages()[0].path
        wanted = self.manual.counterpart(current, language)
        if wanted != self.browser.path:
            self.browser.show_page(wanted)
        else:
            self._page_shown(wanted, "")
        self._fill_navigation()

    def present(self) -> None:
        """Show the window in front of the others."""

        if self.isMinimized():
            self.showNormal()
        else:
            self.show()
        self.raise_()
        self.activateWindow()

    def closeEvent(self, event: QCloseEvent) -> None:  # noqa: N802
        self.settings.setValue(MANUAL_GEOMETRY_KEY, self.saveGeometry())
        super().closeEvent(event)

    def shutdown(self) -> None:
        """Close for good when the main window closes."""

        self.language.unregister_root(self)
        self.close()


__all__ = ["ManualBrowser", "QtManualWindow"]
