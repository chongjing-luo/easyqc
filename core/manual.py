"""Read the documentation that ships with EasyQC, for the documentation window.

The window shows the same files that GitHub shows; there is no second copy.
Every language has its README at the root, which is chapter 1 of the manual, and
a folder in ``docs/manual`` with the other chapters.  A chapter has the same
file name in every folder.  The ``README.md`` of a folder is the contents page
and also the navigation of the window: each ``##`` heading is a group, and each
list item below it that starts with a link is a page.  A new chapter needs a
line there and nothing else.

Parts, chapters and sections are numbered in the files themselves.  Only the
README is not, because it is also the front page on GitHub: here it gets the
title and the chapter number that the contents page gives it.

Input: the Markdown files below the application root, read as UTF-8.
Output: immutable values; nothing is written.
Failure: a missing or unreadable file raises ``ManualError``.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
import posixpath
import re

# The files keep their places beside the code in a checkout and in an
# installed application.
APPLICATION_ROOT = Path(__file__).resolve().parents[1]
MANUAL_DIRECTORY = "docs/manual"
FOLDERS = {"en": f"{MANUAL_DIRECTORY}/en", "zh_CN": f"{MANUAL_DIRECTORY}/zh-CN"}
FRONT_PAGES = {"en": "README.md", "zh_CN": "README.zh-CN.md"}
CONTENTS = {language: f"{folder}/README.md" for language, folder in FOLDERS.items()}
REPOSITORY_URL = "https://github.com/chongjing-luo/easyqc"
FEEDBACK_URL = f"{REPOSITORY_URL}/issues"

_HEADING = re.compile(r"^(#{1,6})\s+(.+?)\s*#*\s*$")
_FENCE = re.compile(r"^\s*(```+|~~~+)")
_LINK = re.compile(r"\[([^\]]*)\]\(([^)\s]+)\)")
_CONTENTS_ITEM = re.compile(r"^\s*[-*]\s+\[([^\]]+)\]\(([^)\s]+)\)")
# Badges and HTML decorate the page on GitHub; they are not text to read here.
_DECORATION = re.compile(r"^\s*(\[!\[|</?[a-zA-Z]|<!--)")
_EXCERPT = 60


class ManualError(RuntimeError):
    """Raised when a page of the documentation cannot be read."""


@dataclass(frozen=True)
class ManualPage:
    """One page: its title in the navigation and its path below the root."""

    title: str
    path: str


@dataclass(frozen=True)
class ManualGroup:
    """Pages that stand together in the navigation."""

    title: str
    pages: tuple[ManualPage, ...]


@dataclass(frozen=True)
class ManualSection:
    """The text below one heading, up to the next heading of any level."""

    level: int
    title: str
    slug: str
    text: str


@dataclass(frozen=True)
class ManualMatch:
    """A section that contains the searched words."""

    page: ManualPage
    section: ManualSection
    excerpt: str


def plain_text(markdown: str) -> str:
    """Return one line of Markdown without its marks."""

    text = _LINK.sub(r"\1", markdown)
    return re.sub(r"[`*]", "", text).replace("\\|", "|").strip()


def heading_slug(title: str) -> str:
    """Return the anchor GitHub gives a heading, so that links work in both."""

    text = plain_text(title).lower()
    return re.sub(r"[^\w\- ]", "", text).replace(" ", "-")


def is_manual_page(path: str) -> bool:
    """Tell whether the window shows this file; other links open on GitHub."""

    return path.endswith(".md") and _language(path) is not None


def _language(path: str) -> str | None:
    """Return the language of a page, or None for any other file."""

    for language, folder in FOLDERS.items():
        if path == FRONT_PAGES[language] or posixpath.dirname(path) == folder:
            return language
    return None


class Manual:
    """The documentation below one application root."""

    def __init__(self, root: Path | str = APPLICATION_ROOT) -> None:
        self.root = Path(root)
        self._sections: dict[str, tuple[ManualSection, ...]] = {}

    def text(self, path: str) -> str:
        """Return a page as Markdown, without badges and HTML lines."""

        text = self._read(path)
        return self._numbered_front_page(path, text) if path in FRONT_PAGES.values() else text

    def _read(self, path: str) -> str:
        try:
            source = (self.root / path).read_text(encoding="utf-8")
        except (OSError, UnicodeError) as error:
            raise ManualError(f"Cannot read {path}: {error}") from error
        kept, fence = [], ""
        for line in source.splitlines():
            fence = _after_line(fence, line)
            if fence or not _DECORATION.match(line):
                kept.append(line)
        return "\n".join(kept) + "\n"

    def _numbered_front_page(self, path: str, text: str) -> str:
        """Give the README the title and number it has in the navigation."""

        try:
            groups = self.contents(_language(path))
        except ManualError:
            return text
        titles = [page.title for group in groups for page in group.pages if page.path == path]
        chapter = re.match(r"\d+", titles[0]) if titles else None
        if chapter is None:
            return text
        lines, fence, count = [], "", 0
        for line in text.splitlines():
            inside = bool(fence)
            fence = _after_line(fence, line)
            heading = None if inside or fence else _HEADING.match(line)
            if heading and len(heading.group(1)) == 1:
                line = f"# {titles[0]}"
            elif heading and len(heading.group(1)) == 2:
                count += 1
                line = f"## {chapter.group()}.{count} {heading.group(2)}"
            lines.append(line)
        return "\n".join(lines) + "\n"

    def contents(self, language: str) -> tuple[ManualGroup, ...]:
        """Return the navigation in ``language``."""

        contents = CONTENTS.get(language, CONTENTS["zh_CN"])
        groups: list[tuple[str, list[ManualPage]]] = []
        for line in self._read(contents).splitlines():
            heading = _HEADING.match(line)
            if heading and len(heading.group(1)) == 2:
                groups.append((plain_text(heading.group(2)), []))
                continue
            item = _CONTENTS_ITEM.match(line)
            if item and groups:
                path = self.resolve(contents, item.group(2))
                if path is not None and is_manual_page(path):
                    groups[-1][1].append(ManualPage(plain_text(item.group(1)), path))
        found = tuple(ManualGroup(title, tuple(pages)) for title, pages in groups if pages)
        if not found:
            raise ManualError(f"{contents} lists no pages")
        return found

    @staticmethod
    def resolve(page: str, target: str) -> str | None:
        """Return the path below the root that a link on ``page`` leads to."""

        target = target.partition("#")[0]
        if re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*:", target):
            return None
        joined = posixpath.normpath(
            posixpath.join(posixpath.dirname(page), target or posixpath.basename(page))
        )
        return None if joined.startswith("..") else joined

    def counterpart(self, path: str, language: str) -> str:
        """Return the same page in ``language``, or ``path`` without one."""

        own = _language(path)
        if own is None or language not in FOLDERS:
            return path
        if path == FRONT_PAGES[own]:
            wanted = FRONT_PAGES[language]
        else:
            wanted = f"{FOLDERS[language]}/{posixpath.basename(path)}"
        return wanted if (self.root / wanted).is_file() else path

    def sections(self, path: str) -> tuple[ManualSection, ...]:
        """Return the sections of a page in reading order."""

        if path not in self._sections:
            self._sections[path] = _split_sections(self.text(path))
        return self._sections[path]

    def search(self, pages: Iterable[ManualPage], query: str) -> tuple[ManualMatch, ...]:
        """Return the sections that contain every word of ``query``, any case."""

        words = query.casefold().split()
        if not words:
            return ()
        matches = []
        for page in pages:
            for section in self.sections(page.path):
                content = f"{section.title}\n{section.text}".casefold()
                if all(word in content for word in words):
                    matches.append(ManualMatch(page, section, _excerpt(section, words[0])))
        return tuple(matches)


def _after_line(fence: str, line: str) -> str:
    """Return the fence that is open after ``line``; empty outside code."""

    mark = _FENCE.match(line)
    if not mark:
        return fence
    if not fence:
        return mark.group(1)
    closes = mark.group(1).startswith(fence) and not line.strip().strip(fence[0])
    return "" if closes else fence


def _split_sections(text: str) -> tuple[ManualSection, ...]:
    found: list[tuple[int, str, str, list[str]]] = []
    used: dict[str, int] = {}
    fence = ""
    for line in text.splitlines():
        inside = bool(fence)
        fence = _after_line(fence, line)
        heading = None if inside or fence else _HEADING.match(line)
        if heading:
            slug = heading_slug(heading.group(2))
            count = used.get(slug, 0)
            used[slug] = count + 1
            found.append(
                (
                    len(heading.group(1)),
                    plain_text(heading.group(2)),
                    f"{slug}-{count}" if count else slug,
                    [],
                )
            )
        elif found:
            found[-1][3].append(line)
    return tuple(
        ManualSection(level, title, slug, "\n".join(lines))
        for level, title, slug, lines in found
    )


def _excerpt(section: ManualSection, word: str) -> str:
    """Return the line around the first match, shortened to fit a tooltip."""

    for line in section.text.splitlines():
        text = plain_text(line)
        start = text.casefold().find(word)
        if start >= 0:
            begin = max(0, start - _EXCERPT // 2)
            end = start + len(word) + _EXCERPT
            return ("…" if begin else "") + text[begin:end] + ("…" if end < len(text) else "")
    return ""


__all__ = [
    "APPLICATION_ROOT",
    "CONTENTS",
    "FOLDERS",
    "FRONT_PAGES",
    "FEEDBACK_URL",
    "REPOSITORY_URL",
    "Manual",
    "ManualError",
    "ManualGroup",
    "ManualMatch",
    "ManualPage",
    "ManualSection",
    "heading_slug",
    "is_manual_page",
    "plain_text",
]
