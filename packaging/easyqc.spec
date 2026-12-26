# -*- mode: python ; coding: utf-8 -*-
"""
PyInstaller spec for EasyQC — 跨平台打包 (Linux / macOS / Windows)

用法:
    python packaging/build.py             # 推荐：由 build.py 设置下面的环境变量
    或 pyinstaller packaging/easyqc.spec   # 直接运行时须自行设置

直接运行时需要的环境变量:
    EASYQC_LINUX_CURSOR_LIBRARY  # Linux：已验证的光标库
    EASYQC_PRODUCT_VERSION       # macOS：产品版本，写进 Info.plist

输出:
    dist/EasyQC/           # 目录模式 (推荐 — 启动更快，方便调试)
    dist/EasyQC/EasyQC     # Linux 可执行文件
    dist/EasyQC/EasyQC.app # macOS .app 包
    dist/EasyQC/EasyQC.exe # Windows 可执行文件
"""

import hashlib
import os
import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_submodules, copy_metadata

_PROJECT_ROOT = Path(SPECPATH).parent
_is_linux = sys.platform.startswith("linux")
_is_macos = sys.platform == "darwin"
_is_windows = sys.platform == "win32"
APP_NAME = "EasyQC"

# 程序图标：由 packaging/make_app_icons.py 按 gui_qt/brand.py 的图形生成并提交。
# Linux 可执行文件不带图标，由 .deb 里的 hicolor 图标和 easyqc.desktop 提供。
_icon_file = None
if _is_windows or _is_macos:
    _icon_file = _PROJECT_ROOT / "packaging" / "icons" / (
        "easyqc.ico" if _is_windows else "easyqc.icns"
    )
    if not _icon_file.is_file():
        raise RuntimeError(f"EasyQC icon file is missing: {_icon_file}")

# Linux cursor library: build.py validates the exact approved deb/ELF first.
binaries = []
_linux_cursor_input = os.environ.get("EASYQC_LINUX_CURSOR_LIBRARY")
if _is_linux:
    if not _linux_cursor_input:
        raise RuntimeError("Linux cursor library input was not provided by build.py")
    _linux_cursor_library = Path(_linux_cursor_input)
    if (
        not _linux_cursor_library.is_file()
        or _linux_cursor_library.name != "libxcb-cursor.so.0"
    ):
        raise RuntimeError("Linux cursor library input is missing or invalid")
    if (
        hashlib.sha256(_linux_cursor_library.read_bytes()).hexdigest()
        != "729297e66519bdb0df3ac8d5a2950e2e09b1e8d0b9eeea33250fce57a27aafa3"
    ):
        raise RuntimeError("Linux cursor library input hash is invalid")
    binaries.append((str(_linux_cursor_library), "."))
elif _linux_cursor_input:
    raise RuntimeError("Linux cursor library input is invalid on this target")

# Product version: build.py resolves it (legacy: easyqc.py; release: release input)
# and hands it over.  Only the macOS bundle writes it into Info.plist.
PRODUCT_VERSION_ENV = "EASYQC_PRODUCT_VERSION"
_product_version = None
if _is_macos:
    _product_version = os.environ.get(PRODUCT_VERSION_ENV)
    if not _product_version:
        raise RuntimeError(
            f"Product version input was not provided by build.py: set {PRODUCT_VERSION_ENV}"
        )

# ============== hidden imports ==============
hiddenimports = [
    # --- sole Qt GUI ---
    "PySide6", "PySide6.QtCore", "PySide6.QtGui", "PySide6.QtWidgets",
    # --- pandas ---
    "pandas._libs.tslibs",
]
# --- Excel readers ---
# pandas imports xlrd and openpyxl by name only when a workbook is opened, so
# PyInstaller's analysis never sees them: collected here, or the installed app
# cannot open .xls / .xlsx.  collect_submodules answers an empty list, without a
# warning, for a package that is not installed, so that is checked first: a
# build environment without them (an outdated build lock) stops here instead of
# turning out such an installer.
import importlib.util
for _reader in ("xlrd", "openpyxl"):
    if importlib.util.find_spec(_reader) is None:
        raise RuntimeError(
            "the Excel readers xlrd and openpyxl are not installed in the build "
            f"environment ({_reader} is missing); install them from packaging/locks"
        )
    hiddenimports += collect_submodules(_reader)

# ============== data files ==============
datas = copy_metadata("platformdirs")

# 说明文档：软件里“说明文档”窗口读的就是仓库里的 README 和 docs/manual。
# 在产物里保持同样的相对位置，页面之间的链接和图片才找得到。
_manual = _PROJECT_ROOT / "docs" / "manual"
_required = [_PROJECT_ROOT / name for name in ("README.md", "README.zh-CN.md")]
_required += [_manual / name / "README.md" for name in ("en", "zh-CN")]
_documents = _required[:2] + sorted(_manual.glob("*/*.md")) + sorted(_manual.rglob("*.png"))
for _document in _required:
    if not _document.is_file() or _document.is_symlink():
        raise RuntimeError(f"Documentation input is missing or invalid: {_document}")
datas += [
    (str(_document), str(_document.parent.relative_to(_PROJECT_ROOT)))
    for _document in _documents
]

# ============== excludes ==============
excludes = [
    "tests", "test", "unittest", "pytest", "doctest",
    "setuptools", "pip", "wheel", "pkg_resources",
    "numpy.tests", "numpy.f2py",
    "pandas.tests",
    "lib2to3", "distutils", "ensurepip",
]

# ============== Analysis ==============
a = Analysis(
    [str(_PROJECT_ROOT / "easyqc.py")],
    pathex=[str(_PROJECT_ROOT)],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=excludes,
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=None,
    noarchive=False,
)

# ============== PYZ ==============
pyz = PYZ(a.pure, a.zipped_data, cipher=None)

# ============== EXE ==============
exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name=APP_NAME,
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=False,                     # GUI 应用，不显示终端
    disable_windowed_traceback=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=str(_icon_file) if _icon_file else None,
    # macOS 特定
    **({"argv_emulation": False} if _is_macos else {}),
)

# ============== COLLECT (目录模式) ==============
coll = COLLECT(
    exe,
    a.binaries,
    a.zipfiles,
    a.datas,
    strip=False,
    upx=True,
    upx_exclude=[],
    name=APP_NAME,
)

# ============== macOS .app Bundle ==============
app = None
if _is_macos:
    app = BUNDLE(
        coll,
        name=f"{APP_NAME}.app",
        icon=str(_icon_file),
        bundle_identifier="edu.bnu.cogneuro.easyqc",
        info_plist={
            "NSHighResolutionCapable": True,
            "CFBundleShortVersionString": _product_version,
            "CFBundleVersion": _product_version,
            "CFBundleName": APP_NAME,
            "CFBundleDisplayName": "EasyQC",
            "CFBundleExecutable": APP_NAME,
            "NSHumanReadableCopyright": "MIT License. (c) 2024-2026 Chongjing Luo.",
        },
    )
