"""The documentation window: entrances, navigation, search, links and appearance."""

from __future__ import annotations

from pathlib import Path

import pytest
from PySide6.QtCore import QEvent, QPoint, QSettings, Qt, QUrl
from PySide6.QtGui import QDesktopServices, QFont, QTextCursor, QTextDocument
from PySide6.QtWidgets import QApplication

from core.app_services import build_app_services
from core.manual import CONTENTS, FEEDBACK_URL, FOLDERS, FRONT_PAGES, Manual
from gui_qt.application import build_product_window
from gui_qt.i18n import get_or_create_language_controller
from gui_qt.manual_window import PAGE_MARGIN, ManualBrowser, QtManualWindow
from gui_qt.theme import apply_easyqc_theme

CHINESE = FOLDERS["zh_CN"]
LISTS = f"{CHINESE}/04-lists.md"
EXAMPLE = f"{CHINESE}/02-isyb-example.md"


@pytest.fixture
def opened(monkeypatch):
    """Addresses handed to the system browser."""

    urls: list[str] = []
    monkeypatch.setattr(
        QDesktopServices, "openUrl", staticmethod(lambda url: urls.append(url.toString()))
    )
    return urls


@pytest.fixture
def window(qtbot, qapp, tmp_path, opened):
    apply_easyqc_theme(qapp)
    language = get_or_create_language_controller()
    language.set_language("zh_CN")
    settings = QSettings(str(tmp_path / "manual.ini"), QSettings.Format.IniFormat)
    window = QtManualWindow(settings=settings)
    qtbot.addWidget(window)
    window.resize(1100, 700)
    window.present()
    qtbot.waitExposed(window)
    yield window
    language.unregister_root(window)


def _titles(window) -> dict[str, list[str]]:
    groups = (window.tree.topLevelItem(row) for row in range(window.tree.topLevelItemCount()))
    return {
        group.text(0): [group.child(row).text(0) for row in range(group.childCount())]
        for group in groups
    }


def _item(window, page_title: str, section: str = ""):
    for item in window._page_items():
        if item.text(0) == page_title:
            if not section:
                return item
            for row in range(item.childCount()):
                if item.child(row).text(0).startswith(section):
                    return item.child(row)
    raise AssertionError((page_title, section))


def _heading_top(window, text: str) -> float:
    """Distance of a heading from the top of the visible page."""

    block = window.browser.document().begin()
    while block.isValid():
        if block.blockFormat().headingLevel() and block.text().startswith(text):
            return window.browser.cursorRect(QTextCursor(block)).top()
        block = block.next()
    raise AssertionError(text)


def test_the_navigation_shows_every_part_of_the_documentation(window) -> None:
    titles = _titles(window)

    assert list(titles) == ["一、认识 EasyQC", "二、分项说明", "三、帮助"]
    assert titles["一、认识 EasyQC"] == ["1 介绍", "2 应用示例：ISYB 数据集"]
    assert len(titles["二、分项说明"]) == 7
    assert titles["三、帮助"] == ["10 安装", "11 常见问题", "12 公式和函数", "13 速查"]
    assert window.browser.path == FRONT_PAGES["zh_CN"]
    assert window.tree.parentWidget() is window.splitter.widget(0)
    # The README, unnumbered on GitHub, is a numbered chapter like the others.
    intro = _item(window, "1 介绍")
    assert intro.child(0).text(0).startswith("1.1 ")
    assert window.browser.toPlainText().startswith("1 介绍")


def test_only_the_reader_unfolds_a_chapter(window, qtbot) -> None:
    assert not any(item.isExpanded() for item in window._page_items())
    lists = _item(window, "4 名单表格")

    window._open_item(lists)
    assert not lists.isExpanded()
    assert window.tree.currentItem() is lists

    # The small arrow in front of the title.
    arrow = window.tree.visualItemRect(lists)
    qtbot.mouseClick(
        window.tree.viewport(),
        Qt.MouseButton.LeftButton,
        pos=QPoint(arrow.left() - 9, arrow.center().y()),
    )
    assert lists.isExpanded()
    assert window.browser.path == LISTS

    # Reading elsewhere leaves it as it is, also after a search.
    window._open_item(_item(window, "5 模块配置"))
    window.search_edit.setText("Freeview")
    window._fill_navigation()
    window._clear_search()
    assert _item(window, "4 名单表格").isExpanded()
    assert not _item(window, "5 模块配置").isExpanded()

    get_or_create_language_controller().set_language("en")
    unfolded = [item.text(0) for item in window._page_items() if item.isExpanded()]
    assert unfolded == ["4 QC lists and tables"]


def test_a_group_folds_by_its_title(window, qtbot) -> None:
    group = window.tree.topLevelItem(1)
    qtbot.mouseClick(
        window.tree.viewport(),
        Qt.MouseButton.LeftButton,
        pos=window.tree.visualItemRect(group).center(),
    )
    assert not group.isExpanded()

    # What is read inside a folded group is marked by the group.
    window.browser.show_page(LISTS)
    assert window.tree.currentItem() is group
    assert not group.isExpanded()


def test_one_button_unfolds_and_folds_all_chapters(window) -> None:
    window.fold_button.click()
    assert all(item.isExpanded() for item in window._page_items())
    assert window.fold_button.toolTip() == "收起全部章节"

    window.fold_button.click()
    assert not any(item.isExpanded() for item in window._page_items())
    assert window.fold_button.toolTip() == "展开全部章节"


def test_the_navigation_can_be_hidden(window) -> None:
    window.navigation_button.click()
    assert window.navigation_panel.isHidden()
    assert window.navigation_button.toolTip() == "展开导航栏"

    window.find_action.trigger()  # searching needs it
    assert not window.navigation_panel.isHidden()


def test_a_section_in_the_navigation_opens_the_page_there(window) -> None:
    window._open_item(_item(window, "4 名单表格", "4.6"))

    assert window.browser.path == LISTS
    assert abs(_heading_top(window, "4.6")) < 60
    assert window.place_label.text() == "二、分项说明  ›  4 名单表格"


def test_reading_on_moves_the_mark_in_an_unfolded_chapter(window, qtbot) -> None:
    window._open_item(_item(window, "4 名单表格"))
    _item(window, "4 名单表格").setExpanded(True)
    assert window.tree.currentItem() is _item(window, "4 名单表格")

    bar = window.browser.verticalScrollBar()
    bar.setValue(bar.maximum() // 2)

    current = window.tree.currentItem()
    assert current.parent() is _item(window, "4 名单表格")
    assert not current.text(0).startswith("4.1 ")


@pytest.mark.parametrize("title", ["1 介绍", "12 公式和函数", "11 常见问题"])
def test_short_sections_at_the_end_of_a_page_are_marked_too(window, title) -> None:
    """They cannot be scrolled up to the top, but they are what was clicked."""

    page = _item(window, title)
    page.setExpanded(True)
    for row in (*range(page.childCount()), *reversed(range(page.childCount()))):
        window._open_item(page.child(row))
        assert window.tree.currentItem() is page.child(row)

    # Scrolling decides again: the end of the page is its last section.
    bar = window.browser.verticalScrollBar()
    bar.setValue(bar.maximum() // 2)
    bar.setValue(bar.maximum())
    assert window.tree.currentItem() is page.child(page.childCount() - 1)
    bar.setValue(0)
    assert window.tree.currentItem() is page


def test_links_between_pages_stay_and_can_be_undone(window, opened) -> None:
    window.browser.show_page(EXAMPLE)
    window.browser.follow(window.browser.page_url(LISTS, "46-筛选排序列显示"))

    assert window.browser.path == LISTS
    assert abs(_heading_top(window, "4.6")) < 60
    window.back_button.click()
    assert window.browser.path == EXAMPLE
    assert window.tree.currentItem() is _item(window, "2 应用示例：ISYB 数据集")
    window.forward_button.click()
    assert window.browser.path == LISTS
    assert opened == []


def test_other_links_open_in_the_system_browser(window, opened, tmp_path) -> None:
    before = window.browser.path
    window.browser.follow(QUrl("https://example.org/x"))
    window.browser.follow(window.browser.page_url("CONTRIBUTING.md"))
    window.feedback_button.click()
    # Nothing outside the application folder is opened.
    window.browser.follow(QUrl.fromLocalFile(str(tmp_path / "other.md")))

    assert opened == [
        "https://example.org/x",
        "https://github.com/chongjing-luo/easyqc/blob/main/CONTRIBUTING.md",
        FEEDBACK_URL,
    ]
    assert window.browser.path == before


def test_search_lists_sections_marks_the_words_and_returns(window, qtbot) -> None:
    window.search_edit.setText("区分列 run")
    qtbot.waitUntil(lambda: "8 结果表格" in _titles(window))
    window._open_first_match()

    assert window.browser.path == f"{CHINESE}/08-results.md"
    marked = {mark.cursor.selectedText() for mark in window.browser.extraSelections()}
    assert marked == {"区分列", "run"}

    window.search_edit.setText("没有这样的词语组合")
    qtbot.waitUntil(lambda: list(_titles(window)) == ["没有找到"])

    window._clear_search()
    assert window.search_edit.text() == ""
    assert "三、帮助" in _titles(window)


def test_the_page_follows_the_language_of_the_interface(window) -> None:
    window.browser.show_page(EXAMPLE)
    get_or_create_language_controller().set_language("en")

    assert window.windowTitle() == "Documentation - EasyQC"
    assert window.browser.path == f"{FOLDERS['en']}/02-isyb-example.md"
    assert "I. Get to know EasyQC" in _titles(window)
    assert window.feedback_button.text() == "Report a problem or idea"

    get_or_create_language_controller().set_language("zh_CN")
    assert window.browser.path == EXAMPLE


def _pictures(window) -> list[int]:
    widths = []
    document = window.browser.document()
    block = document.begin()
    while block.isValid():
        iterator = block.begin()
        while not iterator.atEnd():
            image = iterator.fragment().charFormat().toImageFormat()
            if image.isValid():
                picture = document.resource(
                    QTextDocument.ResourceType.ImageResource, QUrl(image.name())
                )
                size = picture.deviceIndependentSize()
                widths.append(round(size.width()))
            iterator += 1
        block = block.next()
    return widths


def test_pictures_fit_the_text_at_any_width(window, qtbot) -> None:
    window.browser.show_page(EXAMPLE)
    in_the_page = Manual().text(EXAMPLE).count("![")
    assert in_the_page > 1
    for width in (1100, 760):
        window.resize(width, 700)
        qtbot.waitUntil(lambda: window.width() == width)
        space = window.browser.lineWrapColumnOrWidth() - 2 * PAGE_MARGIN
        widths = _pictures(window)
        assert len(widths) == in_the_page
        assert all(0 < item <= space for item in widths)
        assert window.browser.horizontalScrollBar().maximum() == 0


def test_pictures_fit_the_text_on_a_scaled_display(window, qtbot, monkeypatch) -> None:
    """A screen scale of 125 % does not make a picture wider than the text."""

    monkeypatch.setattr(ManualBrowser, "devicePixelRatioF", lambda self: 1.25)
    window.browser.show_page(EXAMPLE)
    for width in (1100, 760):
        window.resize(width, 700)
        qtbot.waitUntil(lambda: window.width() == width)
        space = window.browser.lineWrapColumnOrWidth() - 2 * PAGE_MARGIN
        widths = _pictures(window)
        assert all(0 < item <= space for item in widths), (widths, space)
        assert window.browser.horizontalScrollBar().maximum() == 0


def test_a_table_that_fills_the_text_stays_inside_it(qtbot, qapp, tmp_path, opened) -> None:
    """The fonts of other systems made a table that fills the text reach a pixel past it."""

    get_or_create_language_controller().set_language("zh_CN")
    original = qapp.font()
    larger = QFont(original)
    if larger.pointSizeF() > 0:
        larger.setPointSizeF(larger.pointSizeF() + 1)
    else:
        larger.setPixelSize(larger.pixelSize() + 2)
    qapp.setFont(larger)
    apply_easyqc_theme(qapp)
    window = QtManualWindow(settings=QSettings(str(tmp_path / "manual.ini"), QSettings.Format.IniFormat))
    qtbot.addWidget(window)
    try:
        window.resize(1100, 700)
        window.present()
        qtbot.waitExposed(window)
        window.browser.show_page(EXAMPLE)
        assert window.browser.horizontalScrollBar().maximum() == 0
    finally:
        qapp.setFont(original)
        apply_easyqc_theme(qapp)


def test_headings_are_larger_than_the_text(window) -> None:
    window.browser.show_page(LISTS)
    sizes = {}
    block = window.browser.document().begin()
    while block.isValid():
        level = block.blockFormat().headingLevel()
        if block.text().strip() and level not in sizes:
            sizes[level] = block.begin().fragment().charFormat().font().pointSizeF()
        block = block.next()
    assert sizes[1] > sizes[2] > sizes[3]


def test_a_missing_page_says_so_and_leaves_the_rest_usable(
    qtbot, qapp, tmp_path, opened
) -> None:
    get_or_create_language_controller().set_language("zh_CN")
    (tmp_path / CHINESE).mkdir(parents=True)
    (tmp_path / FRONT_PAGES["zh_CN"]).write_text("# EasyQC\n\nhello\n", encoding="utf-8")
    (tmp_path / CONTENTS["zh_CN"]).write_text(
        "## 开始\n\n- [介绍](../../../README.zh-CN.md)\n- [丢失](04-lists.md)\n", encoding="utf-8"
    )
    window = QtManualWindow(manual=Manual(tmp_path))
    qtbot.addWidget(window)

    window._open_item(_item(window, "丢失"))
    assert "04-lists.md" in window.browser.toPlainText()
    window.search_edit.setText("hello")
    window._open_first_match()
    assert window.browser.path == FRONT_PAGES["zh_CN"]


def test_an_installation_without_the_documentation_does_not_crash(
    qtbot, qapp, tmp_path
) -> None:
    window = QtManualWindow(manual=Manual(tmp_path / "nothing"))
    qtbot.addWidget(window)

    assert "README" in window.place_label.text()
    assert window.feedback_button.text()


def test_the_main_window_opens_one_documentation_window(qtbot, tmp_path: Path) -> None:
    window = build_product_window(build_app_services(tmp_path / "projects.json"))
    qtbot.addWidget(window)
    window.show()
    get_or_create_language_controller().set_language("zh_CN")

    assert window.manual_button.text() == "说明文档"
    # At the bottom left, between the journal and the settings.
    assert (
        window.journal_button.geometry().top()
        < window.manual_button.geometry().top()
        < window.settings_button.geometry().top()
    )
    qtbot.mouseClick(window.manual_button, Qt.MouseButton.LeftButton)
    manual = window.manual_window
    assert manual is not None and manual.isVisible() and not manual.isModal()

    manual.close()
    qtbot.mouseClick(window.navigation_rail_manual_button, Qt.MouseButton.LeftButton)
    assert window.manual_window is manual and manual.isVisible()
    window.manual_action.trigger()
    assert window.manual_window is manual

    window.close()
    assert window.manual_window is None and not manual.isVisible()
    QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


# ------------------------------------------------------------- copying code
def _fenced(text: str) -> list[str]:
    """The code blocks of a Markdown text, also those inside a list."""

    blocks, lines, indent = [], None, 0
    for line in text.splitlines():
        if line.lstrip().startswith("```"):
            if lines is None:
                lines, indent = [], len(line) - len(line.lstrip())
            else:
                blocks.append("\n".join(lines))
                lines = None
        elif lines is not None:
            lines.append(line[indent:])
    return blocks


def test_every_code_block_can_be_copied_as_it_is_written(window) -> None:
    total = 0
    for page in window.pages():
        window.browser.show_page(page.path)
        copied = []
        for item in window.browser.copier.blocks:
            item.button.click()
            copied.append(QApplication.clipboard().text())
        assert copied == _fenced(window.manual.text(page.path)), page.path
        total += len(copied)
    assert total > 60


def test_the_copy_button_stays_at_the_corner_of_its_code(window, qtbot) -> None:
    browser = window.browser
    browser.show_page(f"{CHINESE}/02-isyb-example.md")
    for width, value in ((1100, 0), (1100, 900), (760, 900), (1100, 2000)):
        window.resize(width, 700)
        qtbot.waitUntil(lambda: window.width() == width)
        browser.verticalScrollBar().setValue(value)
        for item in browser.copier.blocks:
            area = item.area.translated(0, -browser.verticalScrollBar().value())
            assert area.contains(item.button.geometry()), (width, value)
            # The code of the first line ends before the button.
            line = browser.document().findBlock(item.first).layout().lineAt(0)
            assert line.x() + line.width() <= item.button.x()


def test_the_button_says_that_the_code_was_copied(window, qtbot) -> None:
    window.browser.show_page(f"{CHINESE}/05-modules.md")
    button = window.browser.copier.blocks[0].button
    assert button.toolTip() == "复制这段代码"
    button.click()
    assert button.toolTip() == "已复制"
    qtbot.waitUntil(lambda: button.toolTip() == "复制这段代码", timeout=4000)
    get_or_create_language_controller().set_language("en")
    assert window.browser.copier.blocks[0].button.toolTip() == "Copy this code"


def _middle_of(browser, text: str) -> QPoint:
    """Bring ``text`` into view and return the middle of it in the viewport."""

    cursor = browser.document().find(text)
    assert not cursor.isNull(), text
    first, last = cursor.selectionStart(), cursor.selectionEnd()
    place = QTextCursor(browser.document())
    place.setPosition((first + last) // 2)
    bar = browser.verticalScrollBar()
    bar.setValue(bar.value() + browser.cursorRect(place).top() - 200)
    return browser.cursorRect(place).center() + QPoint(2, 0)


def test_a_click_on_short_code_copies_it(window, qtbot) -> None:
    browser = window.browser
    browser.show_page(f"{CHINESE}/08-results.md")
    clipboard = QApplication.clipboard()
    formula = "MIN(VALUE([m.rater1.score1]), VALUE([m.rater2.score1]))"

    point = _middle_of(browser, formula)
    qtbot.mouseMove(browser.viewport(), point)
    qtbot.mouseClick(browser.viewport(), Qt.MouseButton.LeftButton, pos=point)
    assert clipboard.text() == formula
    assert browser.copier.short_code(point) == formula

    # Ordinary text and links are left alone, and so is marking with the mouse.
    clipboard.setText("before")
    for text in ("这些函数跳过没评的人", "4.6 节"):
        point = _middle_of(browser, text)
        assert browser.copier.short_code(point) == ""
    point = _middle_of(browser, "这些函数跳过没评的人")
    qtbot.mouseClick(browser.viewport(), Qt.MouseButton.LeftButton, pos=point)
    point = _middle_of(browser, formula)
    qtbot.mousePress(browser.viewport(), Qt.MouseButton.LeftButton, pos=point)
    qtbot.mouseMove(browser.viewport(), point + QPoint(40, 0))
    qtbot.mouseRelease(
        browser.viewport(), Qt.MouseButton.LeftButton, pos=point + QPoint(40, 0)
    )
    assert clipboard.text() == "before"
