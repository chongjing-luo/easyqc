"""``build.py --clean`` must refuse a dist directory that is not ours to delete.

Every test points ``build.PROJECT_ROOT`` / ``build.BUILD_DIR`` / ``build.DIST_DIR``
at pytest's temporary directories before calling ``clean()``: on the real
repository it would delete ``build/`` and every ``__pycache__``.
"""

from __future__ import annotations

from pathlib import Path

import pytest

import build as build_script

FOREIGN_ENTRIES = (".ssh", "important-photos", "notes.md")


def _write(path: Path, text: str = "keep\n") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def _tree(root: Path) -> dict[str, bytes]:
    """Map every regular file below ``root`` to its bytes."""
    return {
        str(path.relative_to(root)): path.read_bytes()
        for path in sorted(root.rglob("*"))
        if path.is_file() and not path.is_symlink()
    }


@pytest.fixture
def isolated_build(monkeypatch, tmp_path, tmp_path_factory):
    """Keep every path ``clean()`` touches inside pytest's temporary dirs.

    Layout, returning ``(script_dir, build_dir, dist_dir)``:

    ``tmp_path/EasyQC-v0.0.0-parent/EasyQC-v0.0.0-repo``  script directory
    ``tmp_path/EasyQC-v0.0.0-parent/EasyQC-v0.0.0-repo/build``  build directory
    ``tmp_path/dist``  dist directory
    ``<other tmp root>``  working directory

    The script directory is named like an artifact so that the "contains the
    script directory" rule alone is what refuses its parent; the per-test
    directories below are named the same way for the same reason.
    """
    script_dir = tmp_path / "EasyQC-v0.0.0-parent" / "EasyQC-v0.0.0-repo"
    script_dir.mkdir(parents=True)
    build_dir = script_dir / "build"
    dist_dir = tmp_path / "dist"
    working_root = tmp_path_factory.mktemp("t45_cwd")
    for name, path in (
        ("PROJECT_ROOT", script_dir),
        ("BUILD_DIR", build_dir),
        ("DIST_DIR", dist_dir),
    ):
        assert path.resolve().is_relative_to(tmp_path.resolve()), name
        monkeypatch.setattr(build_script, name, path)
    monkeypatch.chdir(working_root)
    return script_dir, build_dir, dist_dir


def _fake_home(monkeypatch, tmp_path: Path) -> Path:
    """Return a stand-in home directory (POSIX 的 Path.home() 读 HOME，Windows 读 USERPROFILE)."""
    home = tmp_path / "home" / "EasyQC-v9.9.9-test"
    for variable in ("HOME", "USERPROFILE"):
        monkeypatch.setenv(variable, str(home))
    return home


def _refuse_and_keep_tree(monkeypatch, tmp_path, dist_dir: Path, capsys) -> str:
    """Point DIST_DIR at ``dist_dir`` (still under ``tmp_path``), clean, and
    require a status-1 exit that deleted nothing. Returns the script output."""
    assert dist_dir.resolve().is_relative_to(tmp_path.resolve())
    monkeypatch.setattr(build_script, "DIST_DIR", dist_dir)
    before = _tree(tmp_path)

    with pytest.raises(SystemExit) as excinfo:
        build_script.clean()

    assert excinfo.value.code == 1
    assert _tree(tmp_path) == before, "clean() deleted something before refusing"
    return capsys.readouterr().out


# 验收 1：只装着 EasyQC 产物（含 native/ 里的安装包）时与修复前相同。
def test_clean_removes_dist_holding_only_easyqc_artifacts(isolated_build) -> None:
    _, build_dir, dist_dir = isolated_build
    _write(dist_dir / "EasyQC" / "EasyQC")
    _write(dist_dir / "EasyQC-v1.2.0-linux-x86_64" / "EasyQC")
    _write(dist_dir / "native" / "linux-x86_64" / "EasyQC-1.2.0-linux-x86_64.deb")
    _write(build_dir / "intermediate.txt")

    build_script.clean()

    assert not dist_dir.exists()
    assert not build_dir.exists()


@pytest.mark.parametrize(
    "name",
    ["EasyQC.app", "EasyQC-v1.2.0-windows-AMD64", "EasyQC-v0.9.0-macos-arm64"],
)
def test_clean_removes_dist_holding_each_recognized_artifact_name(
    isolated_build, name
) -> None:
    _, _, dist_dir = isolated_build
    _write(dist_dir / name / "payload.bin")

    build_script.clean()

    assert not dist_dir.exists()


# 访达 / 资源管理器打开过 dist 后留下的系统元数据随目录一起删除，不算外来条目。
@pytest.mark.parametrize(
    "name",
    [
        ".DS_Store",
        "Thumbs.db",
        "desktop.ini",
        ".Spotlight-V100",
        ".Trashes",
        "ehthumbs.db",
    ],
)
def test_clean_removes_dist_holding_artifacts_and_system_metadata_files(
    isolated_build, name
) -> None:
    _, _, dist_dir = isolated_build
    _write(dist_dir / "EasyQC" / "EasyQC")
    if name in (".Spotlight-V100", ".Trashes"):
        _write(dist_dir / name / "cache.bin")
    else:
        _write(dist_dir / name)

    build_script.clean()

    assert not dist_dir.exists()


# 验收 2：有别的东西时一个字节都不动，并点名。
def test_clean_refuses_dist_holding_foreign_entries_and_keeps_every_byte(
    isolated_build, monkeypatch, tmp_path, capsys
) -> None:
    _, build_dir, dist_dir = isolated_build
    _write(dist_dir / "EasyQC-v1.2.0-linux-x86_64" / "EasyQC")
    _write(dist_dir / "important-photos" / "a.txt")
    _write(dist_dir / ".ssh" / "config")
    _write(dist_dir / "notes.md")
    _write(build_dir / "intermediate.txt")

    output = _refuse_and_keep_tree(monkeypatch, tmp_path, dist_dir, capsys)

    for name in FOREIGN_ENTRIES:
        assert name in output
    assert "EASYQC_DIST_DIR" in output


def test_clean_lists_only_real_foreign_entries_beside_system_metadata_files(
    isolated_build, monkeypatch, tmp_path, capsys
) -> None:
    _, _, dist_dir = isolated_build
    _write(dist_dir / "EasyQC" / "EasyQC")
    _write(dist_dir / ".DS_Store")
    _write(dist_dir / "notes.md")

    output = _refuse_and_keep_tree(monkeypatch, tmp_path, dist_dir, capsys)

    assert "notes.md" in output
    assert ".DS_Store" not in output


@pytest.mark.parametrize(
    "name", ["EasyQC-backup", "easyqc", "native-old", "EasyQC.app.bak"]
)
def test_clean_refuses_names_that_only_resemble_artifact_names(
    isolated_build, monkeypatch, tmp_path, capsys, name
) -> None:
    _, _, dist_dir = isolated_build
    _write(dist_dir / name / "payload.bin")

    output = _refuse_and_keep_tree(monkeypatch, tmp_path, dist_dir, capsys)

    assert name in output


def test_clean_lists_at_most_ten_foreign_entries(
    isolated_build, monkeypatch, tmp_path, capsys
) -> None:
    _, _, dist_dir = isolated_build
    for index in range(1, 13):
        _write(dist_dir / f"stray-{index:02d}.txt")

    output = _refuse_and_keep_tree(monkeypatch, tmp_path, dist_dir, capsys)

    for index in range(1, 11):
        assert f"stray-{index:02d}.txt" in output
    for index in range(11, 13):
        assert f"stray-{index:02d}.txt" not in output


# 验收 3：dist 不存在或为空时正常通过。
@pytest.mark.parametrize("state", ["missing", "empty"])
def test_clean_passes_when_dist_is_missing_or_empty(isolated_build, state) -> None:
    _, build_dir, dist_dir = isolated_build
    if state == "empty":
        dist_dir.mkdir()
    _write(build_dir / "intermediate.txt")

    build_script.clean()

    assert not dist_dir.exists()
    assert not build_dir.exists()


# 验收 4：主目录、仓库的上级、当前工作目录、符号链接 —— 删除任何东西之前拒绝。
# 每个目录里只放产物名，保证拦住它的只有被测的那一条规则。
def test_clean_refuses_dist_that_is_the_home_directory(
    isolated_build, monkeypatch, tmp_path, capsys
) -> None:
    _, build_dir, _ = isolated_build
    home = _fake_home(monkeypatch, tmp_path)
    _write(home / "EasyQC" / "EasyQC")
    _write(build_dir / "intermediate.txt")

    _refuse_and_keep_tree(monkeypatch, tmp_path, home, capsys)


def test_clean_names_foreign_entries_even_when_a_location_rule_refuses(
    isolated_build, monkeypatch, tmp_path, capsys
) -> None:
    # EASYQC_DIST_DIR 指向主目录（工单的 Windows 人工步骤）：中止，并列出里面的条目。
    home = _fake_home(monkeypatch, tmp_path)
    _write(home / "notes.md")

    output = _refuse_and_keep_tree(monkeypatch, tmp_path, home, capsys)

    assert "主目录" in output
    assert "notes.md" in output


def test_clean_refuses_dist_that_is_the_parent_of_the_home_directory(
    isolated_build, monkeypatch, tmp_path, capsys
) -> None:
    home = _fake_home(monkeypatch, tmp_path)
    _write(home / "EasyQC" / "EasyQC")

    _refuse_and_keep_tree(monkeypatch, tmp_path, home.parent, capsys)


def test_clean_refuses_dist_that_is_the_parent_of_the_repository(
    isolated_build, monkeypatch, tmp_path, capsys
) -> None:
    script_dir, build_dir, _ = isolated_build
    _write(build_dir / "intermediate.txt")

    _refuse_and_keep_tree(monkeypatch, tmp_path, script_dir.parent, capsys)


@pytest.mark.parametrize("inside", ["itself", "subdirectory"])
def test_clean_refuses_dist_that_contains_the_working_directory(
    isolated_build, monkeypatch, tmp_path, capsys, inside
) -> None:
    _, _, dist_dir = isolated_build
    working_dir = dist_dir if inside == "itself" else dist_dir / "EasyQC-v1.0.0-cwd"
    _write(working_dir / "EasyQC" / "EasyQC")
    monkeypatch.chdir(working_dir)

    _refuse_and_keep_tree(monkeypatch, tmp_path, dist_dir, capsys)


def test_clean_refuses_dist_that_is_a_symlink(
    isolated_build, monkeypatch, tmp_path, capsys
) -> None:
    _, _, dist_dir = isolated_build
    target = tmp_path / "elsewhere"
    _write(target / "EasyQC" / "EasyQC")
    try:
        dist_dir.symlink_to(target, target_is_directory=True)
    except (NotImplementedError, OSError) as exc:
        pytest.skip(f"symlinks are unavailable on this platform: {exc}")

    _refuse_and_keep_tree(monkeypatch, tmp_path, dist_dir, capsys)

    assert dist_dir.is_symlink()
    assert (target / "EasyQC" / "EasyQC").is_file()


def test_require_disposable_dist_refuses_filesystem_root(
    isolated_build, tmp_path, capsys
) -> None:
    # 文件系统根只能交给护栏函数本身；clean() 绝不拿它来调用。
    with pytest.raises(SystemExit) as excinfo:
        build_script._require_disposable_dist(Path(tmp_path.anchor))

    assert excinfo.value.code == 1
    assert "文件系统根" in capsys.readouterr().out


# 验收 5：BUILD_DIR 照旧删除，脚本目录下的 __pycache__ 处理不变。
def test_clean_still_removes_build_dir_and_pycache(isolated_build) -> None:
    script_dir, build_dir, dist_dir = isolated_build
    _write(build_dir / "intermediate.txt")
    _write(dist_dir / "EasyQC" / "EasyQC")
    pycache = script_dir / "gui_qt" / "__pycache__"
    _write(pycache / "app.cpython-310.pyc")
    _write(script_dir / "gui_qt" / "app.py")

    build_script.clean()

    assert not build_dir.exists()
    assert not pycache.exists()
    assert (script_dir / "gui_qt" / "app.py").is_file()
