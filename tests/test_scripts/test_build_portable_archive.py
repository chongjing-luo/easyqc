"""Zipping one frozen EasyQC so that it runs where it is unpacked.

The archive is what people without administrator rights download: it must be
the frozen tree, bit for bit, with its executable bits and its symbolic links,
plus instructions that name this version and this system.  Anything else — a
missing executable, a link that would dangle elsewhere, a version that is not
the one in easyqc.py — stops before an archive exists.
"""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import stat
import zipfile

import pytest

from scripts import build_portable_archive as portable
from scripts.build_native_installer import NativeInstallerError

VERSION = portable.read_product_version(portable.PROJECT_ROOT)
REVISION = "a" * 40
TARGETS = ("linux-x86_64", "windows-x86_64", "macos-arm64", "macos-x86_64")


def _frozen_tree(root: Path, target: str) -> Path:
    """A small stand-in for what build.py freezes for one target."""

    if target.startswith("macos"):
        app = root / "EasyQC.app"
        executable = app / "Contents" / "MacOS" / "EasyQC"
    else:
        app = root / "EasyQC-frozen"
        executable = app / ("EasyQC.exe" if target == "windows-x86_64" else "EasyQC")
    executable.parent.mkdir(parents=True)
    executable.write_bytes(b"program\n")
    internal = app / "_internal"
    (internal / "python").mkdir(parents=True)
    (internal / "python" / "base.zip").write_bytes(b"PK\x05\x06" + b"\0" * 18)
    (internal / "libQt.so.6.1.0").write_bytes(b"\x7fELF" + b"\0" * 20)
    (app / "empty").mkdir()
    if os.name == "posix":
        # Fixed bits, whatever the umask of the machine running the tests.
        for path in (executable, internal / "libQt.so.6.1.0"):
            os.chmod(path, 0o755)
        os.chmod(internal / "python" / "base.zip", 0o644)
        os.symlink("libQt.so.6.1.0", internal / "libQt.so.6")
    return app


def _request(app: Path, output: Path, target: str, **overrides) -> portable.PortableRequest:
    values = {
        "version": VERSION,
        "target": target,
        "app_path": app,
        "output_dir": output,
        "source_revision": REVISION,
    }
    values.update(overrides)
    return portable.PortableRequest(**values)


def _build(tmp_path: Path, target: str, **overrides) -> tuple[Path, list[zipfile.ZipInfo]]:
    """Build one archive the way the command does, with its manifest and checksum."""

    app = _frozen_tree(tmp_path / "frozen", target)
    request = _request(app, tmp_path / "native" / "portable", target, **overrides)
    archive = portable.build_portable_archive(request)
    portable.write_portable_metadata(request, archive)
    with zipfile.ZipFile(archive) as zipped:
        return archive, zipped.infolist()


def _unix_mode(info: zipfile.ZipInfo) -> int:
    return stat.S_IMODE(info.external_attr >> 16)


# ---- what the archive holds ---------------------------------------------------


def test_archive_name_carries_version_target_and_variant() -> None:
    assert portable.archive_name("1.4.0", "windows-x86_64") == "EasyQC-1.4.0-windows-x86_64.zip"
    assert (
        portable.archive_name("1.4.0", "linux-x86_64", "ubuntu-24.04")
        == "EasyQC-1.4.0-linux-x86_64-ubuntu-24.04.zip"
    )


@pytest.mark.parametrize("target", TARGETS)
def test_the_archive_holds_one_folder_with_the_program_and_the_instructions(
    tmp_path: Path, target: str
) -> None:
    archive, entries = _build(tmp_path, target)

    assert archive.name == portable.archive_name(VERSION, target)
    names = [info.filename for info in entries]
    assert names[0] == "EasyQC/"
    assert all(name.startswith("EasyQC/") for name in names), names
    assert f"EasyQC/{portable.README_NAME}" in names
    inside = "EasyQC/EasyQC.app/" if target.startswith("macos") else "EasyQC/"
    executable = "Contents/MacOS/EasyQC" if target.startswith("macos") else (
        "EasyQC.exe" if target == "windows-x86_64" else "EasyQC"
    )
    assert inside + executable in names
    assert inside + "_internal/python/base.zip" in names
    assert inside + "empty/" in names


@pytest.mark.parametrize(
    ("target", "variant", "expected"),
    [
        ("linux-x86_64", "ubuntu-22.04", ["./EasyQC", "Ubuntu 22.04", "~/.local/share/EasyQC/"]),
        ("linux-x86_64", "ubuntu-24.04", ["Ubuntu 24.04", f"native-{VERSION}"]),
        ("windows-x86_64", None, ["EasyQC.exe", "仍要运行", "Windows 11"]),
        ("macos-arm64", None, ["EasyQC.app", "Apple 芯片", "macOS 13 及以上"]),
        ("macos-x86_64", None, ["EasyQC.app", "Intel chip", "macOS 13 or newer"]),
    ],
)
def test_the_instructions_name_this_version_and_this_system(
    tmp_path: Path, target: str, variant: str | None, expected: list[str]
) -> None:
    app = _frozen_tree(tmp_path / "frozen", target)
    text = portable.readme_text(_request(app, tmp_path / "out", target, variant=variant))

    assert VERSION in text
    for fragment in expected:
        assert fragment in text, fragment
    assert "{" not in text and "}" not in text


@pytest.mark.skipif(os.name != "posix", reason="permission bits and links are a POSIX matter")
def test_executable_bits_and_symbolic_links_are_kept(tmp_path: Path) -> None:
    archive, entries = _build(tmp_path, "linux-x86_64")
    by_name = {info.filename: info for info in entries}

    executable = by_name["EasyQC/EasyQC"]
    assert stat.S_ISREG(executable.external_attr >> 16)
    assert _unix_mode(executable) == 0o755
    assert _unix_mode(by_name["EasyQC/_internal/python/base.zip"]) == 0o644
    assert _unix_mode(by_name["EasyQC/_internal/libQt.so.6.1.0"]) == 0o755

    link = by_name["EasyQC/_internal/libQt.so.6"]
    assert stat.S_ISLNK(link.external_attr >> 16)
    with zipfile.ZipFile(archive) as zipped:
        assert zipped.read("EasyQC/_internal/libQt.so.6") == b"libQt.so.6.1.0"

    empty = by_name["EasyQC/empty/"]
    assert stat.S_ISDIR(empty.external_attr >> 16)


@pytest.mark.parametrize("target", TARGETS)
def test_every_entry_carries_the_same_time_and_the_unix_creator(tmp_path: Path, target: str) -> None:
    _, entries = _build(tmp_path, target)

    assert entries
    for info in entries:
        assert info.date_time == (1980, 1, 1, 0, 0, 0), info.filename
        assert info.create_system == 3, info.filename


@pytest.mark.parametrize("target", TARGETS)
def test_the_same_tree_gives_the_same_archive(tmp_path: Path, target: str) -> None:
    first, _ = _build(tmp_path / "first", target)
    second, _ = _build(tmp_path / "second", target)

    assert first.read_bytes() == second.read_bytes()


def test_manifest_and_checksums_describe_the_archive(tmp_path: Path) -> None:
    archive, _ = _build(tmp_path, "linux-x86_64", variant="ubuntu-22.04")
    output = archive.parent
    manifest = json.loads((output / portable.MANIFEST_NAME).read_text(encoding="utf-8"))

    assert manifest == {
        "schema": "easyqc-portable-archive-v1",
        "product": "EasyQC",
        "version": VERSION,
        "target": "linux-x86_64",
        "variant": "ubuntu-22.04",
        "source_revision": REVISION,
        "artifact": archive.name,
        "size_bytes": archive.stat().st_size,
        "sha256": hashlib.sha256(archive.read_bytes()).hexdigest(),
        "signed": False,
    }
    line = f"{manifest['sha256']}  {archive.name}\n"
    assert (output / portable.CHECKSUMS_NAME).read_text(encoding="utf-8") == line

    plain, _ = _build(tmp_path / "plain", "windows-x86_64")
    assert json.loads((plain.parent / portable.MANIFEST_NAME).read_text(encoding="utf-8"))[
        "variant"
    ] is None


# ---- what is refused ----------------------------------------------------------


@pytest.mark.parametrize("target", TARGETS)
def test_a_missing_executable_is_refused(tmp_path: Path, target: str) -> None:
    app = _frozen_tree(tmp_path / "frozen", target)
    app.joinpath(*portable._EXECUTABLE[target]).unlink()
    output = tmp_path / "out"

    with pytest.raises(NativeInstallerError, match="executable is missing"):
        portable.build_portable_archive(_request(app, output, target))
    assert not output.exists() or not any(output.iterdir())


def test_a_macos_archive_needs_the_app_bundle(tmp_path: Path) -> None:
    app = _frozen_tree(tmp_path / "frozen", "macos-arm64")
    renamed = app.with_name("NotEasyQC")
    app.rename(renamed)

    with pytest.raises(NativeInstallerError, match="must be the EasyQC.app bundle"):
        portable.build_portable_archive(_request(renamed, tmp_path / "out", "macos-arm64"))


@pytest.mark.skipif(os.name != "posix", reason="links are a POSIX matter")
@pytest.mark.parametrize(
    ("link", "reason"),
    [
        ("../outside", "leaves the application"),
        ("/usr/lib/libQt.so.6", "absolute path"),
    ],
)
def test_a_link_that_would_dangle_elsewhere_is_refused(
    tmp_path: Path, link: str, reason: str
) -> None:
    app = _frozen_tree(tmp_path / "frozen", "linux-x86_64")
    (app / "dangling").symlink_to(link)

    with pytest.raises(NativeInstallerError, match=reason):
        portable.build_portable_archive(_request(app, tmp_path / "out", "linux-x86_64"))


def test_the_output_directory_must_be_new(tmp_path: Path) -> None:
    app = _frozen_tree(tmp_path / "frozen", "windows-x86_64")
    output = tmp_path / "out"
    portable.build_portable_archive(_request(app, output, "windows-x86_64"))

    with pytest.raises(NativeInstallerError, match="not empty"):
        portable.build_portable_archive(_request(app, output, "windows-x86_64"))


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("source_revision", "ABCDEF"),
        ("source_revision", "a" * 39),
        ("variant", "Ubuntu 24.04"),
        ("variant", "../x"),
        ("version", "1.4.0;rm"),
    ],
)
def test_malformed_fields_are_refused(tmp_path: Path, field: str, value: str) -> None:
    app = _frozen_tree(tmp_path / "frozen", "linux-x86_64")

    with pytest.raises(NativeInstallerError):
        portable.build_portable_archive(
            _request(app, tmp_path / "out", "linux-x86_64", **{field: value})
        )


# ---- the command --------------------------------------------------------------


def test_main_refuses_a_version_other_than_the_one_in_easyqc_py(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    app = _frozen_tree(tmp_path / "frozen", "linux-x86_64")
    output = tmp_path / "out"

    status = portable.main(
        [
            "--version", "9.9.9", "--target", "linux-x86_64", "--app-path", str(app),
            "--output-dir", str(output), "--source-revision", REVISION,
        ]
    )

    assert status == 2
    assert "does not match easyqc.py EASYQC_VERSION" in capsys.readouterr().err
    assert not output.exists() or not any(output.iterdir())


def test_main_reports_where_the_archive_and_its_metadata_are(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    app = _frozen_tree(tmp_path / "frozen", "windows-x86_64")
    output = tmp_path / "out"

    status = portable.main(
        [
            "--version", VERSION, "--target", "windows-x86_64", "--app-path", str(app),
            "--output-dir", str(output), "--source-revision", REVISION,
        ]
    )

    assert status == 0
    reported = json.loads(capsys.readouterr().out)
    assert Path(reported["archive"]) == output / portable.archive_name(VERSION, "windows-x86_64")
    assert Path(reported["manifest"]).is_file()
    assert Path(reported["checksums"]).is_file()
    assert reported["signed"] is False
