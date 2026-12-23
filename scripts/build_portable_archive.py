"""Zip one frozen EasyQC so that it runs where it is unpacked, without installing.

Runs in the installer workflow (``.github/workflows/native-installers.yml``)
after ``build.py`` has frozen the application.  The archive holds one folder,
``EasyQC/``: the application exactly as it was frozen (Linux and Windows: the
onedir folder, macOS: ``EasyQC.app``) and ``HOW-TO-RUN.txt``.  Executable bits
are kept and symbolic links stay links, so what comes out is the tree that was
verified; on macOS the workflow unpacks the archive with ``ditto`` and checks
the bundle's signature again.  Entries are written in a fixed order with a
fixed time, so one tree always gives the same archive.

Fail loud: a missing executable, a symbolic link that leaves the tree or names
an absolute path, a version other than the one in ``easyqc.py``, a malformed
revision or an output directory that is not new all stop with a non-zero
status.

    python scripts/build_portable_archive.py --version 1.4.0 \
        --target linux-x86_64 --variant ubuntu-22.04 \
        --app-path dist/EasyQC-v1.4.0-linux-x86_64 \
        --output-dir dist/native/linux-x86_64-ubuntu-22.04/portable \
        --source-revision 0123456789abcdef0123456789abcdef01234567

Next to the archive it writes ``portable-manifest.json`` and ``SHA256SUMS``,
which scripts/publish_release_assets.py checks before uploading anything.
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import stat
import sys
import tempfile
from typing import Iterator, Literal
import zipfile

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from scripts.build_native_installer import (  # noqa: E402
    NativeInstallerError,
    normalize_version,
    read_product_version,
)

Target = Literal["linux-x86_64", "windows-x86_64", "macos-arm64", "macos-x86_64"]

_TARGETS: tuple[Target, ...] = (
    "linux-x86_64",
    "windows-x86_64",
    "macos-arm64",
    "macos-x86_64",
)
# Where the program to start lives below the frozen application.
_EXECUTABLE: dict[str, tuple[str, ...]] = {
    "linux-x86_64": ("EasyQC",),
    "windows-x86_64": ("EasyQC.exe",),
    "macos-arm64": ("Contents", "MacOS", "EasyQC"),
    "macos-x86_64": ("Contents", "MacOS", "EasyQC"),
}
_BUNDLE_NAME = "EasyQC.app"
_REVISION = re.compile(r"^[0-9a-f]{40}$")
_VARIANT = re.compile(r"^[a-z0-9][a-z0-9.-]*$")

TOP_FOLDER = "EasyQC"
README_NAME = "HOW-TO-RUN.txt"
README_TEMPLATE = Path("packaging") / "portable" / "HOW-TO-RUN.txt"
MANIFEST_NAME = "portable-manifest.json"
CHECKSUMS_NAME = "SHA256SUMS"
MANIFEST_SCHEMA = "easyqc-portable-archive-v1"
# The earliest time a zip entry can carry: the same for every entry, so that
# rebuilding the same tree gives the same bytes.
_FIXED_TIME = (1980, 1, 1, 0, 0, 0)

# What HOW-TO-RUN.txt says about starting and about the system, per target.
_NOTES: dict[str, dict[str, str]] = {
    "linux-x86_64": {
        "start_zh": (
            "打开解压出来的 EasyQC 文件夹，双击 EasyQC；或者在这个文件夹里打开终端，"
            "运行 ./EasyQC。\n"
            "如果双击没有反应，在文件管理器里右键 EasyQC › 属性 › 权限，"
            "勾选“允许作为程序执行”后再试。"
        ),
        "start_en": (
            "Open the unpacked EasyQC folder and double-click EasyQC, or open a "
            "terminal in that folder and run ./EasyQC.\n"
            "If double-clicking does nothing, right-click EasyQC › Properties › "
            "Permissions and tick “Allow executing file as program”."
        ),
        "first_open_zh": "Linux 一般不拦。",
        "first_open_en": "Linux usually does not.",
        "settings_zh": "~/.local/share/EasyQC/ 下以 native-{version} 命名的文件夹。",
        "settings_en": "the folder named native-{version} under ~/.local/share/EasyQC/.",
    },
    "windows-x86_64": {
        "start_zh": "打开解压出来的 EasyQC 文件夹，双击 EasyQC.exe。",
        "start_en": "Open the unpacked EasyQC folder and double-click EasyQC.exe.",
        "first_open_zh": (
            "提示“Windows 已保护你的电脑”时，点“更多信息”，再点“仍要运行”。"
        ),
        "first_open_en": (
            "at “Windows protected your PC” click “More info”, then “Run anyway”."
        ),
        "settings_zh": "%LOCALAPPDATA%\\EasyQC\\ 下以 native-{version} 命名的文件夹。",
        "settings_en": (
            "the folder named native-{version} under %LOCALAPPDATA%\\EasyQC\\."
        ),
    },
}
# Both macOS targets start the same way; they differ in the chip they name.
for _target, _chip_zh, _chip_en in (
    ("macos-arm64", "Apple 芯片", "Apple silicon"),
    ("macos-x86_64", "Intel 芯片", "an Intel chip"),
):
    _NOTES[_target] = {
        "start_zh": (
            "打开解压出来的 EasyQC 文件夹，双击 EasyQC.app。"
            "也可以把 EasyQC.app 拖到“应用程序”文件夹里。"
        ),
        "start_en": (
            "Open the unpacked EasyQC folder and double-click EasyQC.app. "
            "You can also drag EasyQC.app into your Applications folder."
        ),
        "first_open_zh": (
            "提示无法验证开发者时：打开“系统设置 › 隐私与安全性”，"
            "在 EasyQC 一条旁点“仍要打开”。"
        ),
        "first_open_en": (
            "at “cannot be opened because the developer cannot be verified” open "
            "System Settings › Privacy & Security and click “Open Anyway” next to EasyQC."
        ),
        "settings_zh": (
            "~/Library/Application Support/EasyQC/ 下以 native-{version} 命名的文件夹。"
        ),
        "settings_en": (
            "the folder named native-{version} under "
            "~/Library/Application Support/EasyQC/."
        ),
        "chip_zh": _chip_zh,
        "chip_en": _chip_en,
    }

_REQUIREMENTS: dict[str, dict[str, str]] = {
    "ubuntu-22.04": {
        "zh": "Ubuntu 22.04 或更新的 64 位桌面版。",
        "en": "Ubuntu 22.04 or newer, 64-bit, with a desktop.",
    },
    "ubuntu-24.04": {
        "zh": "Ubuntu 24.04 的 64 位桌面版。",
        "en": "Ubuntu 24.04, 64-bit, with a desktop.",
    },
}


@dataclass(frozen=True)
class PortableRequest:
    """One validated-intent portable archive build."""

    version: str
    target: Target
    app_path: Path
    output_dir: Path
    source_revision: str
    variant: str | None = None


def archive_name(version: str, target: str, variant: str | None = None) -> str:
    """The file name in the release: version, target, and the variant when there is one."""

    suffix = f"-{variant}" if variant else ""
    return f"EasyQC-{version}-{target}{suffix}.zip"


def validate_request(request: PortableRequest) -> None:
    """Validate every field before anything is read or written."""

    normalize_version(request.version)
    if request.target not in _TARGETS:
        raise NativeInstallerError(f"unsupported target: {request.target}")
    if request.variant is not None and _VARIANT.fullmatch(request.variant) is None:
        raise NativeInstallerError(
            f"variant must be lowercase letters, digits, dots and hyphens: {request.variant!r}"
        )
    if _REVISION.fullmatch(request.source_revision) is None:
        raise NativeInstallerError("source revision is invalid")
    app_path = Path(request.app_path)
    if app_path.is_symlink() or not app_path.is_dir():
        raise NativeInstallerError(f"frozen application is missing: {app_path}")
    if request.target.startswith("macos") and app_path.name != _BUNDLE_NAME:
        raise NativeInstallerError(
            f"macOS application must be the {_BUNDLE_NAME} bundle: {app_path}"
        )
    executable = app_path.joinpath(*_EXECUTABLE[request.target])
    if executable.is_symlink() or not executable.is_file():
        raise NativeInstallerError(f"application executable is missing: {executable}")
    if os.name == "posix" and not os.access(executable, os.X_OK):
        raise NativeInstallerError(f"application executable is not executable: {executable}")
    output_dir = Path(request.output_dir)
    if output_dir.is_symlink():
        raise NativeInstallerError(f"output directory is a symbolic link: {output_dir}")
    if output_dir.exists():
        if not output_dir.is_dir():
            raise NativeInstallerError(f"output directory is not a directory: {output_dir}")
        if any(output_dir.iterdir()):
            raise NativeInstallerError(f"output directory is not empty: {output_dir}")


# ---- the tree that goes into the archive --------------------------------------


@dataclass(frozen=True)
class _Entry:
    """One member of the archive, by its path below the top folder."""

    name: PurePosixPath
    kind: str  # "dir", "file" or "link"
    source: Path
    mode: int  # permission bits of a file; directories are always 0755

    @property
    def unix_mode(self) -> int:
        if self.kind == "link":
            return stat.S_IFLNK | 0o777
        if self.kind == "dir":
            return stat.S_IFDIR | 0o755
        return stat.S_IFREG | self.mode


def _walk(directory: Path, relative: PurePosixPath, root: str) -> Iterator[_Entry]:
    """Every directory, file and link below ``directory``, in a fixed order.

    A link must stay inside the tree and be relative: an absolute link, or one
    that points out of the folder, would be dangling wherever the user unpacks.
    """

    here = os.path.abspath(directory)
    for child in sorted(os.scandir(directory), key=lambda entry: entry.name):
        path = Path(child.path)
        name = relative / child.name
        if child.is_symlink():
            target = os.readlink(path)
            if os.path.isabs(target):
                raise NativeInstallerError(
                    f"symbolic link names an absolute path: {name} -> {target}"
                )
            resolved = os.path.normpath(os.path.join(here, target))
            if os.path.commonpath([root, resolved]) != root:
                raise NativeInstallerError(
                    f"symbolic link leaves the application: {name} -> {target}"
                )
            yield _Entry(name, "link", path, 0)
        elif child.is_dir(follow_symlinks=False):
            yield _Entry(name, "dir", path, 0o755)
            yield from _walk(path, name, root)
        elif child.is_file(follow_symlinks=False):
            if os.name == "posix":
                mode = stat.S_IMODE(child.stat(follow_symlinks=False).st_mode) & 0o777
            else:
                # Windows keeps no permission bits; say what the file is for.
                mode = 0o755 if path.suffix.lower() == ".exe" else 0o644
            yield _Entry(name, "file", path, mode)
        else:
            raise NativeInstallerError(
                f"not a file, a directory or a symbolic link: {name}"
            )


def collect_entries(request: PortableRequest) -> tuple[_Entry, ...]:
    """The frozen application as it goes below the top folder, in archive order."""

    app_path = Path(request.app_path)
    if request.target.startswith("macos"):
        top = _Entry(PurePosixPath(_BUNDLE_NAME), "dir", app_path, 0o755)
        inside = _walk(app_path, PurePosixPath(_BUNDLE_NAME), os.path.abspath(app_path))
        return (top, *inside)
    return tuple(_walk(app_path, PurePosixPath(), os.path.abspath(app_path)))


# ---- HOW-TO-RUN.txt -----------------------------------------------------------


def readme_text(request: PortableRequest, template: str | None = None) -> str:
    """HOW-TO-RUN.txt for this archive: the repository template, filled in."""

    if template is None:
        template_path = PROJECT_ROOT / README_TEMPLATE
        if template_path.is_symlink() or not template_path.is_file():
            raise NativeInstallerError(f"HOW-TO-RUN template is missing: {template_path}")
        template = template_path.read_text(encoding="utf-8")
    notes = _NOTES[request.target]
    if request.target == "linux-x86_64":
        known = _REQUIREMENTS.get(request.variant or "")
        requirements_zh = (
            known["zh"] if known else f"64 位 Linux 桌面版（{request.variant}）。"
        )
        requirements_en = (
            known["en"] if known else f"64-bit Linux with a desktop ({request.variant})."
        )
        desktop_zh = "需要带图形界面的桌面系统；极简系统或服务器上缺界面库，打不开。"
        desktop_en = (
            "A desktop installation is required: without the desktop libraries "
            "of a graphical session the program cannot open."
        )
    else:
        chip = notes.get("chip_zh")
        requirements_zh = f"macOS 13 及以上（{chip}）。" if chip else "Windows 11，64 位。"
        requirements_en = (
            f"macOS 13 or newer ({notes.get('chip_en')})." if chip else "Windows 11, 64-bit."
        )
        desktop_zh = desktop_en = ""
    values = {
        "version": request.version,
        "title": f"（{request.variant}）" if request.variant else "",
        "start_zh": notes["start_zh"],
        "start_en": notes["start_en"],
        "first_open_zh": notes["first_open_zh"],
        "first_open_en": notes["first_open_en"],
        "settings_zh": notes["settings_zh"].format(version=request.version),
        "settings_en": notes["settings_en"].format(version=request.version),
        "requirements_zh": " ".join(part for part in (requirements_zh, desktop_zh) if part),
        "requirements_en": " ".join(part for part in (requirements_en, desktop_en) if part),
    }
    return template.format(**values)


# ---- writing ------------------------------------------------------------------


def _info(name: str, unix_mode: int) -> zipfile.ZipInfo:
    """One entry with the fixed time; a directory's name ends with a slash."""

    if stat.S_ISDIR(unix_mode) != bool(name.endswith("/")):
        raise NativeInstallerError(f"directory entries must end with a slash: {name!r}")
    info = zipfile.ZipInfo(name, date_time=_FIXED_TIME)
    info.create_system = 3  # unix: the mode bits are what unzip, ditto and Finder read
    info.compress_type = zipfile.ZIP_DEFLATED
    info.external_attr = unix_mode << 16
    if stat.S_ISDIR(unix_mode):
        info.external_attr |= 0x10
    return info


def _write_archive(path: Path, entries: tuple[_Entry, ...], readme: str) -> None:
    top = TOP_FOLDER + "/"
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
        archive.writestr(_info(top, stat.S_IFDIR | 0o755), b"")
        for entry in entries:
            slash = "/" if entry.kind == "dir" else ""
            info = _info(f"{TOP_FOLDER}/{entry.name}{slash}", entry.unix_mode)
            if entry.kind == "link":
                archive.writestr(info, os.readlink(entry.source).encode("utf-8"))
            elif entry.kind == "dir":
                archive.writestr(info, b"")
            else:
                with entry.source.open("rb") as source, archive.open(info, "w") as target:
                    shutil.copyfileobj(source, target, 1024 * 1024)
        info = _info(f"{TOP_FOLDER}/{README_NAME}", stat.S_IFREG | 0o644)
        archive.writestr(info, readme.encode("utf-8"))


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for block in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _write_atomic(path: Path, data: bytes) -> None:
    handle, temporary = tempfile.mkstemp(dir=str(path.parent), prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(handle, "wb") as target:
            target.write(data)
        os.replace(temporary, path)
    except BaseException:
        try:
            os.unlink(temporary)
        except OSError:
            pass
        raise


def write_portable_metadata(request: PortableRequest, archive: Path) -> tuple[Path, Path]:
    """Write the manifest and the checksum of one archive, beside it."""

    output_dir = Path(request.output_dir).resolve(strict=True)
    if archive.parent.resolve(strict=True) != output_dir:
        raise NativeInstallerError("portable archive is outside the output directory")
    digest = _sha256(archive)
    manifest = {
        "schema": MANIFEST_SCHEMA,
        "product": "EasyQC",
        "version": request.version,
        "target": request.target,
        "variant": request.variant,
        "source_revision": request.source_revision,
        "artifact": archive.name,
        "size_bytes": archive.stat().st_size,
        "sha256": digest,
        "signed": False,
    }
    manifest_path = output_dir / MANIFEST_NAME
    checksums_path = output_dir / CHECKSUMS_NAME
    _write_atomic(checksums_path, f"{digest}  {archive.name}\n".encode("utf-8"))
    _write_atomic(
        manifest_path,
        (
            json.dumps(manifest, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
            + "\n"
        ).encode("utf-8"),
    )
    return manifest_path, checksums_path


def build_portable_archive(request: PortableRequest) -> Path:
    """Write the archive of one frozen application into a new output directory."""

    validate_request(request)
    output_dir = Path(request.output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    archive = output_dir / archive_name(request.version, request.target, request.variant)
    entries = collect_entries(request)
    readme = readme_text(request)
    handle, temporary = tempfile.mkstemp(dir=str(output_dir), prefix=".portable-", suffix=".zip")
    os.close(handle)
    try:
        _write_archive(Path(temporary), entries, readme)
        if archive.exists():
            raise NativeInstallerError(f"portable archive already exists: {archive}")
        os.replace(temporary, archive)
    except BaseException:
        try:
            os.unlink(temporary)
        except OSError:
            pass
        raise
    return archive


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Zip one frozen EasyQC so that it runs where it is unpacked"
    )
    parser.add_argument("--version", required=True, help="release version, e.g. 1.0.0")
    parser.add_argument("--target", required=True, choices=_TARGETS)
    parser.add_argument(
        "--variant",
        help="what distinguishes archives of one target, e.g. ubuntu-22.04 or ubuntu-24.04",
    )
    parser.add_argument(
        "--app-path",
        required=True,
        type=Path,
        help="PyInstaller onedir or EasyQC.app produced on this host",
    )
    parser.add_argument(
        "--output-dir",
        required=True,
        type=Path,
        help="new or empty directory for the archive and its integrity metadata",
    )
    parser.add_argument(
        "--source-revision",
        required=True,
        help="exact lowercase 40-character git SHA",
    )
    args = parser.parse_args(argv)

    try:
        requested_version = normalize_version(args.version)
        product_version = read_product_version(PROJECT_ROOT)
        if requested_version != product_version:
            raise NativeInstallerError(
                "requested archive version does not match easyqc.py "
                f"EASYQC_VERSION: {requested_version} != {product_version}"
            )
        request = PortableRequest(
            version=requested_version,
            target=args.target,
            app_path=args.app_path,
            output_dir=args.output_dir,
            source_revision=args.source_revision,
            variant=args.variant,
        )
        archive = build_portable_archive(request)
        manifest, checksums = write_portable_metadata(request, archive)
    except NativeInstallerError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    print(
        json.dumps(
            {
                "archive": str(archive),
                "manifest": str(manifest),
                "checksums": str(checksums),
                "signed": False,
            },
            ensure_ascii=False,
            sort_keys=True,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
