"""The documentation shown in the application: reading it, and the pages themselves."""

from __future__ import annotations

from pathlib import Path
import re

import pytest

from core.manual import (
    CONTENTS,
    MANUAL_DIRECTORY,
    Manual,
    ManualError,
    heading_slug,
    is_manual_page,
)

LINK = re.compile(r"!?\[[^\]]*\]\(([^)\s]+)\)")


@pytest.fixture
def small(tmp_path: Path) -> Manual:
    directory = tmp_path / MANUAL_DIRECTORY
    directory.mkdir(parents=True)
    (tmp_path / "README.md").write_text(
        '<img src="logo.png">\n\n# EasyQC\n\n[![License](https://x/y.svg)](LICENSE)\n\nText\n',
        encoding="utf-8",
    )
    (directory / "README.md").write_text(
        "# 手册\n\n## 开始\n\n- [介绍](../../README.md)：说明\n- [列表](04-lists.md)\n"
        "- [开发](../../CONTRIBUTING.md)\n\n## 空\n\n没有页面\n",
        encoding="utf-8",
    )
    (directory / "04-lists.md").write_text(
        "# 4 名单\n\n## 4.1 `easyqcid` 列\n\n编号不重复。\n\n```bash\n# not a heading\n<b>\n```\n\n"
        "## 说明\n\n一\n\n## 说明\n\n二 Freeview\n",
        encoding="utf-8",
    )
    (directory / "04-lists.en.md").write_text("# 4 Lists\n", encoding="utf-8")
    return Manual(tmp_path)


def test_the_contents_page_is_the_navigation(small: Manual) -> None:
    groups = small.contents("zh_CN")

    assert [group.title for group in groups] == ["开始"]
    assert [(page.title, page.path) for page in groups[0].pages] == [
        ("介绍", "README.md"),
        ("列表", "docs/manual/04-lists.md"),
    ]


def test_badges_and_html_are_left_out_but_code_is_kept(small: Manual) -> None:
    front = small.text("README.md")
    assert "License" not in front and "<img" not in front and "Text" in front
    assert "<b>" in small.text("docs/manual/04-lists.md")


def test_sections_skip_code_and_number_repeated_headings(small: Manual) -> None:
    sections = small.sections("docs/manual/04-lists.md")

    assert [(item.level, item.title, item.slug) for item in sections] == [
        (1, "4 名单", "4-名单"),
        (2, "4.1 easyqcid 列", "41-easyqcid-列"),
        (2, "说明", "说明"),
        (2, "说明", "说明-1"),
    ]


def test_search_needs_every_word_and_ignores_case(small: Manual) -> None:
    pages = small.contents("zh_CN")[0].pages

    found = small.search(pages, "freeview 二")
    assert [(item.page.title, item.section.slug, item.excerpt) for item in found] == [
        ("列表", "说明-1", "二 Freeview")
    ]
    assert small.search(pages, "freeview 编号") == ()
    assert small.search(pages, "  ") == ()


def test_a_page_opens_in_the_other_language_when_it_exists(small: Manual) -> None:
    chinese, english = "docs/manual/04-lists.md", "docs/manual/04-lists.en.md"
    assert small.counterpart(chinese, "en") == english
    assert small.counterpart(english, "zh_CN") == chinese
    assert small.counterpart("README.md", "en") == "README.md"


def test_links_out_of_the_root_and_web_links_are_not_pages() -> None:
    assert Manual.resolve("docs/manual/a.md", "../../../secret.md") is None
    assert Manual.resolve("README.md", "https://example.org/a.md") is None
    assert Manual.resolve("docs/manual/a.md", "#x") == "docs/manual/a.md"
    assert not is_manual_page("docs/development.md")


def test_a_missing_page_is_reported(small: Manual) -> None:
    with pytest.raises(ManualError, match="nothing.md"):
        small.text("docs/manual/nothing.md")


# ------------------------------------------------------- the shipped pages
@pytest.fixture(scope="module")
def shipped() -> Manual:
    return Manual()


def _shipped_pages(manual: Manual) -> list[str]:
    names = [path.name for path in (manual.root / MANUAL_DIRECTORY).glob("*.md")]
    return ["README.md", "README.en.md", *(f"{MANUAL_DIRECTORY}/{name}" for name in sorted(names))]


def test_every_chapter_is_in_the_navigation(shipped: Manual) -> None:
    listed = {
        page.path
        for language in CONTENTS
        for group in shipped.contents(language)
        for page in group.pages
    }
    assert listed | set(CONTENTS.values()) == set(_shipped_pages(shipped))


def test_the_navigation_covers_what_was_asked_for(shipped: Manual) -> None:
    for language in CONTENTS:
        paths = [page.path for group in shipped.contents(language) for page in group.pages]
        assert paths[0].startswith("README")
        assert "quickstart" in paths[1]
        assert "docs/manual/10-worked-example.md" in paths
        assert "docs/manual/12-faq.md" in paths


def test_parts_chapters_and_sections_are_numbered_without_gaps(shipped: Manual) -> None:
    parts = {"zh_CN": ("一、", "二、", "三、", "四、"), "en": ("I. ", "II. ", "III. ", "IV. ")}
    for language in CONTENTS:
        groups = shipped.contents(language)
        assert [
            group.title.startswith(part)
            for group, part in zip(groups, parts[language], strict=True)
        ] == [True] * 4
        pages = [page for group in groups for page in group.pages]
        for chapter, page in enumerate(pages, 1):
            assert page.title.startswith(f"{chapter} "), page
            sections = shipped.sections(page.path)
            assert sections[0].title.startswith(f"{chapter} "), page
            numbers = [item.title.split()[0] for item in sections if item.level == 2]
            assert numbers == [f"{chapter}.{n}" for n in range(1, len(numbers) + 1)], page
            name = page.path.rpartition("/")[2]
            assert name.startswith(("README", f"{chapter:02d}-")), page


def test_every_link_and_picture_leads_somewhere(shipped: Manual) -> None:
    broken = []
    for page in _shipped_pages(shipped):
        text = re.sub(r"```.*?```", "", shipped.text(page), flags=re.S)
        for target in LINK.findall(re.sub(r"`[^`]*`", "", text)):
            path = shipped.resolve(page, target)
            if path is None:
                assert target.startswith("https://"), (page, target)
                continue
            anchor = target.partition("#")[2]
            if not (shipped.root / path).exists():
                broken.append((page, target))
            elif anchor and anchor not in {item.slug for item in shipped.sections(path)}:
                broken.append((page, target))
    assert broken == []


def test_slugs_follow_github() -> None:
    assert heading_slug("6.5 Connectome Workbench（wb_view）") == "65-connectome-workbenchwb_view"
    assert heading_slug("10.9 对照配好的项目 ISYB") == "109-对照配好的项目-isyb"
