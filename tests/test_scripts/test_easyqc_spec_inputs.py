"""``easyqc.spec`` must refuse to build without the files it bundles.

The spec's own
logic is under test, not its text: ``spec_project`` executes the real spec with
``SPECPATH`` pointing into a temporary project, the PyInstaller classes
replaced by stand-ins that record their arguments, and the Linux cursor input
``build.py`` would provide.  Neither a PyInstaller install nor a build is
needed.

The same harness covers the second input ``build.py`` hands over: the product
version the macOS bundle writes into its ``Info.plist``.
"""

from __future__ import annotations

import importlib.util
import re
import sys
import types
from pathlib import Path
from types import SimpleNamespace
from typing import NamedTuple

import pytest

import build as build_script

DOCUMENTS = (
    "README.md",
    "README.zh-CN.md",
    "docs/manual/en/README.md",
    "docs/manual/en/11-install.md",
    "docs/manual/zh-CN/README.md",
    "docs/manual/zh-CN/images/project.png",
    "docs/manual/images/view-web.png",
)
PRODUCT_VERSION_ENV = "EASYQC_PRODUCT_VERSION"
_REAL_FIND_SPEC = importlib.util.find_spec


class _PyInstallerCall(NamedTuple):
    """Arguments one PyInstaller class was called with."""

    args: tuple
    kwargs: dict


class _SpecRun(NamedTuple):
    """One execution of the spec: the names it bound and the PyInstaller calls."""

    namespace: dict
    calls: dict


class _RecordingClass:
    """Stand-in for a PyInstaller spec class.

    It remembers its arguments and answers with an object that offers the
    attributes the spec reads from ``Analysis`` (``a.pure``, ``a.datas``, ...).
    """

    def __init__(self, name: str, calls: dict) -> None:
        self._name = name
        self._calls = calls

    def __call__(self, *args: object, **kwargs: object) -> SimpleNamespace:
        self._calls[self._name] = _PyInstallerCall(args, kwargs)
        return SimpleNamespace(
            pure=[], zipped_data=[], scripts=[], binaries=[], zipfiles=[], datas=[]
        )


class _SpecProject:
    """A temporary project root that the real ``easyqc.spec`` is executed against."""

    def __init__(
        self, easyqc_root: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        self.root = tmp_path / "project"
        self.root.mkdir()
        for document in DOCUMENTS:
            path = self.root / document
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"document")
        self._tmp_path = tmp_path
        self._monkeypatch = monkeypatch
        self._spec_path = easyqc_root / "packaging" / "easyqc.spec"
        self._spec_text = self._spec_path.read_text(encoding="utf-8")
        # Packages the spec asked PyInstaller to collect, in order; those in
        # ``missing_packages`` are reported by importlib as not installed.
        self.collected: list[str] = []
        self.missing_packages: set[str] = set()

    def run(self) -> _SpecRun:
        """Executes the spec; returns what it bound and the PyInstaller calls it made."""
        calls: dict[str, _PyInstallerCall] = {}
        namespace = {"SPECPATH": str(self.root / "packaging")}
        for name in ("Analysis", "PYZ", "EXE", "COLLECT", "BUNDLE"):
            namespace[name] = _RecordingClass(name, calls)
        self._replace_module(
            "PyInstaller.utils.hooks",
            copy_metadata=lambda name: [(f"{name}-0.0.0.dist-info", f"{name}-0.0.0.dist-info")],
            collect_submodules=self._collect_submodules,
        )
        # The spec asks importlib whether a package is installed before it asks
        # PyInstaller to collect it: those in ``missing_packages`` are absent.
        self._monkeypatch.setattr(importlib.util, "find_spec", self._find_spec)
        if sys.platform.startswith("linux"):
            self._provide_linux_cursor_library()
        exec(compile(self._spec_text, str(self._spec_path), "exec"), namespace)
        return _SpecRun(namespace, calls)

    def _collect_submodules(self, name: str) -> list[str]:
        """Stand-in for PyInstaller's collector: the package and one submodule."""
        self.collected.append(name)
        return [name, f"{name}._stand_in"]

    def _find_spec(self, name: str, *args: object, **kwargs: object):
        """``importlib.util.find_spec`` with the missing packages absent."""
        if name in self.missing_packages:
            return None
        return _REAL_FIND_SPEC(name, *args, **kwargs)

    def _replace_module(self, name: str, **attributes) -> None:
        """Makes ``import name`` inside the spec resolve to a stand-in module."""
        stand_in = types.ModuleType(name)
        for attribute, value in attributes.items():
            setattr(stand_in, attribute, value)
        self._monkeypatch.setitem(sys.modules, name, stand_in)

    def _provide_linux_cursor_library(self) -> None:
        """Hands the spec the cursor input ``build.py`` provides for a Linux build.

        The approved library is not available to a test: the file only has the
        expected name, and ``hashlib`` is a stand-in that answers with the
        approved digest.
        """
        cursor = self._tmp_path / build_script.LINUX_CURSOR_SONAME
        cursor.write_bytes(b"\0")
        self._monkeypatch.setenv(build_script.LINUX_CURSOR_ENV, str(cursor))
        approved = SimpleNamespace(hexdigest=lambda: build_script.LINUX_CURSOR_LIBRARY_SHA256)
        self._replace_module("hashlib", sha256=lambda payload: approved)


@pytest.fixture
def spec_project(easyqc_root: Path, tmp_path: Path, monkeypatch) -> _SpecProject:
    """Temporary project root plus ``run()``, which executes the real spec against it."""
    return _SpecProject(easyqc_root, tmp_path, monkeypatch)


def test_spec_bundles_the_documentation_where_its_links_expect_it(
    spec_project: _SpecProject,
) -> None:
    _write_icons(spec_project.root)
    # Developer documentation is not shown in the application.
    guide = spec_project.root / "docs" / "development.md"
    guide.write_bytes(b"x")

    datas = spec_project.run().namespace["datas"]

    placed = {
        (Path(target) / Path(source).name).as_posix()
        for source, target in datas
        if source.startswith(str(spec_project.root))
    }
    assert placed == set(DOCUMENTS)


@pytest.mark.parametrize("name", ["README.md", "README.zh-CN.md", "docs/manual/en/README.md"])
def test_spec_fails_without_the_front_pages_of_the_documentation(
    spec_project: _SpecProject, name: str
) -> None:
    _write_icons(spec_project.root)
    (spec_project.root / name).unlink()

    with pytest.raises(RuntimeError, match="Documentation input"):
        spec_project.run()


def _write_icons(root: Path) -> None:
    icons = root / "packaging" / "icons"
    icons.mkdir(parents=True)
    for name in ("easyqc.ico", "easyqc.icns"):
        (icons / name).write_bytes(b"icon")


@pytest.mark.parametrize("version", ["1.2.0", "3.4.5"])
def test_macos_bundle_carries_the_product_version_build_py_provides(
    spec_project: _SpecProject, monkeypatch: pytest.MonkeyPatch, version: str
) -> None:
    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setenv(PRODUCT_VERSION_ENV, version)
    _write_icons(spec_project.root)

    info_plist = spec_project.run().calls["BUNDLE"].kwargs["info_plist"]

    assert info_plist["CFBundleShortVersionString"] == version
    assert info_plist["CFBundleVersion"] == version


def test_macos_spec_refuses_to_build_without_a_product_version(
    spec_project: _SpecProject, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.delenv(PRODUCT_VERSION_ENV, raising=False)
    _write_icons(spec_project.root)

    with pytest.raises(RuntimeError, match=PRODUCT_VERSION_ENV):
        spec_project.run()


@pytest.mark.parametrize(
    ("platform_name", "name"), [("win32", "easyqc.ico"), ("darwin", "easyqc.icns")]
)
def test_the_program_carries_the_easyqc_icon(
    spec_project: _SpecProject,
    monkeypatch: pytest.MonkeyPatch,
    platform_name: str,
    name: str,
) -> None:
    monkeypatch.setattr(sys, "platform", platform_name)
    monkeypatch.setenv(PRODUCT_VERSION_ENV, "1.2.0")
    _write_icons(spec_project.root)
    icon = spec_project.root / "packaging" / "icons" / name

    calls = spec_project.run().calls

    assert calls["EXE"].kwargs["icon"] == str(icon)
    if platform_name == "darwin":
        assert calls["BUNDLE"].kwargs["icon"] == str(icon)

    icon.unlink()
    with pytest.raises(RuntimeError, match=re.escape(name)):
        spec_project.run()


@pytest.mark.parametrize("platform_name", ["linux", "win32"])
def test_spec_ignores_the_product_version_outside_macos(
    spec_project: _SpecProject, monkeypatch: pytest.MonkeyPatch, platform_name: str
) -> None:
    """build.py sets the variable on every platform; only the macOS bundle reads it."""
    monkeypatch.setattr(sys, "platform", platform_name)
    monkeypatch.setenv(PRODUCT_VERSION_ENV, "not a version")
    _write_icons(spec_project.root)

    calls = spec_project.run().calls

    assert "BUNDLE" not in calls


def test_spec_collects_the_excel_readers_pandas_loads_by_name(
    spec_project: _SpecProject,
) -> None:
    """pandas imports xlrd and openpyxl by name only when a workbook is opened, so
    PyInstaller's static analysis never sees them.  Without them a frozen app
    cannot open .xls / .xlsx although pandas itself is bundled."""
    _write_icons(spec_project.root)

    hidden = spec_project.run().calls["Analysis"].kwargs["hiddenimports"]

    assert spec_project.collected == ["xlrd", "openpyxl"]
    assert {"xlrd", "xlrd._stand_in", "openpyxl", "openpyxl._stand_in"} <= set(hidden)


@pytest.mark.parametrize("package", ["xlrd", "openpyxl"])
def test_spec_refuses_to_build_when_an_excel_reader_is_not_installed(
    spec_project: _SpecProject, package: str
) -> None:
    """A build environment without the readers (an outdated build lock) must stop
    here and say why, not turn out an installer that cannot open Excel files."""
    _write_icons(spec_project.root)
    spec_project.missing_packages.add(package)

    with pytest.raises(RuntimeError, match="Excel readers .*packaging/locks"):
        spec_project.run()
