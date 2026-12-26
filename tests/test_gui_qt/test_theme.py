from __future__ import annotations

import atexit
import functools
import re
import shutil
import tempfile
from pathlib import Path

import pytest
from PySide6.QtCore import QEvent
from PySide6.QtGui import QFont
from PySide6.QtWidgets import QComboBox, QPushButton, QVBoxLayout, QWidget

from gui_qt import theme as theme_module
from gui_qt.theme import (
    COMBO_POPUP_MAX_VISIBLE_ITEMS,
    COMBO_POPUP_MIN_VISIBLE_ITEMS,
    CONTROL_HEIGHT,
    CONTENT_MARGIN,
    MINIMUM_TEXT_PIXELS,
    NAVIGATION_ROW_HEIGHT,
    MessageLabel,
    apply_easyqc_theme,
    build_theme_stylesheet,
    code_font,
    set_button_role,
)


def test_theme_uses_stable_logical_metrics():
    assert CONTENT_MARGIN == 20
    assert CONTROL_HEIGHT >= 32
    assert NAVIGATION_ROW_HEIGHT >= 42


def test_theme_combo_popups_show_all_short_lists_and_a_useful_long_window(qapp):
    apply_easyqc_theme(qapp)
    short_combo = QComboBox()
    short_combo.addItems(
        (
            "按 easyqcid 合并列",
            "追加行",
            "替换现有名单",
        )
    )
    long_combo = QComboBox()
    long_combo.addItems(tuple(f"Option {index}" for index in range(12)))

    try:
        short_combo.show()
        long_combo.show()
        qapp.processEvents()

        short_row_height = max(
            short_combo.view().sizeHintForRow(0),
            short_combo.fontMetrics().lineSpacing(),
        )
        long_row_height = max(
            long_combo.view().sizeHintForRow(0),
            long_combo.fontMetrics().lineSpacing(),
        )
        longest_short_text = max(
            short_combo.fontMetrics().horizontalAdvance(short_combo.itemText(index))
            for index in range(short_combo.count())
        )

        assert short_combo.maxVisibleItems() == short_combo.count()
        assert short_combo.view().minimumHeight() >= (
            short_row_height * short_combo.count()
        )
        assert short_combo.view().minimumWidth() >= longest_short_text
        assert long_combo.maxVisibleItems() == COMBO_POPUP_MAX_VISIBLE_ITEMS
        assert long_combo.maxVisibleItems() >= COMBO_POPUP_MIN_VISIBLE_ITEMS
        assert long_combo.view().minimumHeight() >= (
            long_row_height * COMBO_POPUP_MIN_VISIBLE_ITEMS
        )
    finally:
        short_combo.close()
        long_combo.close()


def test_semantic_button_roles_are_properties_not_absolute_geometry(qapp):
    original_stylesheet = qapp.styleSheet()
    button = QPushButton("Open")
    root = QWidget()
    button.setParent(root)

    try:
        apply_easyqc_theme(qapp)
        set_button_role(button, "primary")

        assert button.property("role") == "primary"
        assert button.minimumHeight() == CONTROL_HEIGHT
        assert "position:" not in qapp.styleSheet()
        assert "QPushButton[role=\"primary\"]" in qapp.styleSheet()
    finally:
        qapp.setStyleSheet(original_stylesheet)


def test_reapplying_identical_theme_does_not_repolish_live_widgets(qapp):
    class StyleProbe(QWidget):
        def __init__(self):
            super().__init__()
            self.style_changes = 0

        def event(self, event):
            if event.type() == QEvent.Type.StyleChange:
                self.style_changes += 1
            return super().event(event)

    probe = StyleProbe()
    probe.show()
    apply_easyqc_theme(qapp)
    qapp.processEvents()
    after_first_apply = probe.style_changes

    apply_easyqc_theme(qapp)
    qapp.processEvents()

    assert probe.style_changes == after_first_apply
    probe.close()


def test_reapplying_theme_after_host_suffix_preserves_host_rules_without_duplication(
    qapp,
):
    class StyleProbe(QWidget):
        def __init__(self):
            super().__init__()
            self.style_changes = 0

        def event(self, event):
            if event.type() == QEvent.Type.StyleChange:
                self.style_changes += 1
            return super().event(event)

    original_stylesheet = qapp.styleSheet()
    original_theme = qapp.property("_easyqc_theme_stylesheet")
    host_prefix = "QWidget#hostPrefix { background: #abcdef; }"
    host_suffix = "QLabel#hostSuffix { color: #123456; }"

    try:
        qapp.setStyleSheet(host_prefix)
        apply_easyqc_theme(qapp)
        easyqc_theme = qapp.property("_easyqc_theme_stylesheet")
        assert qapp.styleSheet().count(
            "/* EasyQC managed theme: start */"
        ) == 1
        qapp.setStyleSheet(f"{qapp.styleSheet()}\n{host_suffix}")

        apply_easyqc_theme(qapp)

        assert qapp.styleSheet().count(easyqc_theme) == 1
        assert qapp.styleSheet().count(
            "/* EasyQC managed theme: start */"
        ) == 1
        assert host_prefix in qapp.styleSheet()
        assert host_suffix in qapp.styleSheet()

        stale_managed_theme = (
            "/* EasyQC managed theme: start */\n"
            "QWidget#staleManagedTheme { color: #fedcba; }\n"
            "/* EasyQC managed theme: end */"
        )
        qapp.setStyleSheet(
            f"{qapp.styleSheet()}\n{stale_managed_theme}"
        )
        apply_easyqc_theme(qapp)

        assert qapp.styleSheet().count(
            "/* EasyQC managed theme: start */"
        ) == 1
        assert "staleManagedTheme" not in qapp.styleSheet()
        assert host_prefix in qapp.styleSheet()
        assert host_suffix in qapp.styleSheet()

        probe = StyleProbe()
        probe.show()
        qapp.processEvents()
        before_stale_property = probe.style_changes
        qapp.setProperty(
            "_easyqc_theme_stylesheet",
            easyqc_theme[: len(easyqc_theme) // 2],
        )
        apply_easyqc_theme(qapp)
        qapp.processEvents()

        assert qapp.styleSheet().count(easyqc_theme) == 1
        assert qapp.styleSheet().count(
            "/* EasyQC managed theme: start */"
        ) == 1
        assert host_prefix in qapp.styleSheet()
        assert host_suffix in qapp.styleSheet()
        assert probe.style_changes == before_stale_property
        probe.close()
    finally:
        qapp.setStyleSheet(original_stylesheet)
        qapp.setProperty("_easyqc_theme_stylesheet", original_theme)


@pytest.fixture
def asset_cache(monkeypatch, tmp_path):
    """Rebuild theme assets from scratch with every candidate under ``tmp_path``.

    Returns ``(cache_dir, temporary_root)``: the per-user cache directory the
    theme tries first, and the directory a temporary fallback is created in.
    """

    cache_dir = tmp_path / "cache"
    temporary_root = tmp_path / "tmp"
    temporary_root.mkdir()

    class FakePlatformDirs:
        def __init__(self, appname: str, *, appauthor: bool) -> None:
            assert appname == "EasyQC"
            assert appauthor is False
            self.user_cache_path = cache_dir

    monkeypatch.setattr("platformdirs.PlatformDirs", FakePlatformDirs)
    monkeypatch.setattr(tempfile, "tempdir", str(temporary_root))
    monkeypatch.setattr(theme_module, "_ASSET_CACHE", None)
    return cache_dir, temporary_root


@pytest.fixture
def exit_callbacks(monkeypatch):
    """Collect what the theme registers with atexit.

    The real registry cannot be listed from Python, and pytest's own exit must
    not run what the test collected.
    """

    registered = []

    def register(func, *args, **kwargs):
        registered.append(functools.partial(func, *args, **kwargs))
        return func

    monkeypatch.setattr(atexit, "register", register)
    return registered


def _block_cache_directory(cache_dir: Path) -> None:
    """Put a regular file where the cache directory belongs: ``mkdir()`` then
    fails for every user, root included."""
    cache_dir.write_text("not a directory", encoding="utf-8")


def _temporary_prefix() -> str:
    """The prefix the theme gives the temporary directories it creates."""
    return f"easyqc-theme-{theme_module._asset_digest()}-"


def _foreign_theme_directory(temporary_root: Path) -> Path:
    """A same-prefix temporary directory that this process did not create."""
    foreign = temporary_root / f"{_temporary_prefix()}foreign"
    foreign.mkdir()
    (foreign / "owned-by-another-process.png").write_bytes(b"png")
    return foreign


def test_theme_assets_use_the_cache_directory_without_creating_a_temporary_one(
    qapp,
    asset_cache,
    exit_callbacks,
):
    cache_dir, temporary_root = asset_cache

    paths = theme_module.theme_asset_paths()

    assert Path(paths["check"]).is_relative_to(cache_dir)
    assert Path(paths["check"]).is_file()
    assert list(temporary_root.iterdir()) == []
    assert exit_callbacks == []


def test_fallback_theme_assets_are_removed_at_exit_without_touching_foreign_directories(
    qapp,
    asset_cache,
    exit_callbacks,
):
    cache_dir, temporary_root = asset_cache
    _block_cache_directory(cache_dir)
    foreign = _foreign_theme_directory(temporary_root)

    paths = theme_module.theme_asset_paths()

    created = [path for path in temporary_root.iterdir() if path != foreign]
    assert len(created) == 1
    assert created[0].name.startswith(_temporary_prefix())
    assert Path(paths["check"]).parent == created[0]
    assert Path(paths["check"]).is_file()
    assert len(exit_callbacks) == 1

    exit_callbacks[0]()  # the interpreter runs this at process exit

    assert not created[0].exists()
    assert (foreign / "owned-by-another-process.png").read_bytes() == b"png"
    exit_callbacks[0]()  # already gone: exit must not raise either


def test_no_temporary_directory_is_left_behind_when_no_asset_location_is_writable(
    qapp,
    monkeypatch,
    asset_cache,
):
    cache_dir, temporary_root = asset_cache
    _block_cache_directory(cache_dir)
    foreign = _foreign_theme_directory(temporary_root)

    def unwritable(_directory):
        raise OSError("read-only")

    monkeypatch.setattr(theme_module, "_write_assets", unwritable)

    assert theme_module.theme_asset_paths() == {}
    assert list(temporary_root.iterdir()) == [foreign]
    assert (foreign / "owned-by-another-process.png").read_bytes() == b"png"


def test_theme_still_builds_when_the_rejected_temporary_directory_cannot_be_removed(
    qapp,
    monkeypatch,
    asset_cache,
):
    cache_dir, _temporary_root = asset_cache
    _block_cache_directory(cache_dir)

    def unwritable(_directory):
        raise OSError("read-only")

    def failing_rmtree(_directory, ignore_errors=False):
        # Like the real rmtree: a failing removal is quiet only on request.
        if not ignore_errors:
            raise OSError("device busy")

    monkeypatch.setattr(theme_module, "_write_assets", unwritable)
    monkeypatch.setattr(shutil, "rmtree", failing_rmtree)

    assert theme_module.theme_asset_paths() == {}


def _theme_pixels(rule: str) -> int:
    """The text size the stylesheet gives one rule."""
    body = build_theme_stylesheet().split(rule + " {", 1)[1].split("}", 1)[0]
    return int(re.search(r"font-size: (\d+)px", body).group(1))


@pytest.mark.parametrize("pixels", [10, 13, 15, 20])
def test_headings_stay_larger_than_text_whatever_size_the_desktop_uses(qapp, pixels):
    """Fixed heading sizes were smaller than the text of a desktop with large fonts."""
    original = QFont(qapp.font())
    font = QFont(original)
    font.setPixelSize(pixels)
    try:
        qapp.setFont(font)
        apply_easyqc_theme(qapp)

        # Measured as the theme measures it: Windows reports a font asked for
        # in pixels as one in points.
        text = theme_module.font_pixels(qapp.font())
        assert text == max(pixels, MINIMUM_TEXT_PIXELS)
        assert _theme_pixels("QLabel#journalHeading") > _theme_pixels("QLabel#journalTitle")
        assert _theme_pixels("QLabel#journalTitle") > text
        assert _theme_pixels('QLabel[role="cardTitle"]') > text
        assert _theme_pixels("QLabel#startupMeta") < text
        assert theme_module.font_pixels(code_font()) >= text
    finally:
        qapp.setFont(original)
        apply_easyqc_theme(qapp)


@pytest.mark.parametrize("pixels", [10, 20])
def test_a_font_asked_for_in_pixels_is_measured_in_pixels(qapp, pixels):
    font = QFont(qapp.font())
    font.setPixelSize(pixels)
    assert theme_module.font_pixels(font) == pixels


def test_a_message_line_takes_no_space_while_empty(qtbot):
    host = QWidget()
    qtbot.addWidget(host)
    layout = QVBoxLayout(host)
    line = MessageLabel("", host)
    layout.addWidget(line)
    host.show()

    assert not line.isVisible()
    line.setText("Loading")
    assert line.isVisible()
    line.setText("")
    assert not line.isVisible()
