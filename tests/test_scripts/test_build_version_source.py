"""``build.py`` takes the product version from one place: ``easyqc.py``.

``--version`` used to default to the literal ``1.0.0`` whatever the product
declared, and ``easyqc.spec`` wrote the same literal into the macOS
``Info.plist``.  Now a missing ``--version`` is resolved from the
``EASYQC_VERSION`` literal of ``easyqc.py``, and ``run_pyinstaller`` hands the
version in use to the spec through ``EASYQC_PRODUCT_VERSION``.  The release
path has no ``scripts/`` to read: there the version is the release input's.

The legacy flow is driven through ``build.main`` with the environment checks,
the artifact checks and the smoke test replaced by stand-ins that only record;
``run_pyinstaller`` itself stays real and the PyInstaller subprocess is
captured.  Nothing is built.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path
import subprocess
import sys
from types import ModuleType
from typing import NamedTuple

import pytest

import build as build_script
from scripts.build_native_installer import read_product_version


EASYQC_ROOT = Path(__file__).resolve().parents[2]
VERSION_ENV = "EASYQC_PRODUCT_VERSION"
ABORT_MESSAGE = "无法读取产品版本"


def _checkout(root: Path, version_source: str) -> Path:
    """A self-contained checkout: the entry declares the version, never runs."""
    root.mkdir(parents=True, exist_ok=True)
    (root / "easyqc.py").write_text(version_source, encoding="utf-8")
    (root / "easyqc.spec").write_text("# fixture spec: never executed\n", encoding="utf-8")
    return root


def _declaring(version: str) -> str:
    return f'raise RuntimeError("must not execute")\nEASYQC_VERSION = "{version}"\n'


class _LegacyBuild(NamedTuple):
    """One legacy flow: what it handed to PyInstaller and to the later steps."""

    environments: list[dict[str, str]]
    renamed: list[str]
    steps: list[str]

    def run(self, argv: list[str]) -> None:
        build_script.main(argv)


def _legacy_build(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, checkout: Path
) -> _LegacyBuild:
    """Runs ``build.main`` against ``checkout`` on a macOS-like host.

    macOS is the platform whose spec reads the version, and unlike Linux it
    needs no cursor input.  Every path ``build.py`` would write to is moved
    into ``tmp_path``.
    """
    environments: list[dict[str, str]] = []
    renamed: list[str] = []
    steps: list[str] = []
    for name, value in (
        ("SCRIPT_DIR", checkout),
        ("DIST_DIR", tmp_path / "dist"),
        ("BUILD_DIR", tmp_path / "build"),
    ):
        monkeypatch.setattr(build_script, name, value)
    monkeypatch.setattr(build_script, "SYSTEM", "Darwin")
    for check in ("check_python", "check_pyinstaller", "check_deps"):
        monkeypatch.setattr(build_script, check, lambda *args, **kwargs: None)
    for step in (
        "write_common_license_bundle",
        "verify_common_bundle",
        "_artifact_manifest",
        "_verify_artifact_unchanged_after_smoke",
        "smoke_test",
        "verify_output",
    ):
        def stand_in(*args, step: str = step, **kwargs) -> None:
            steps.append(step)

        monkeypatch.setattr(build_script, step, stand_in)

    def rename(version: str) -> Path:
        renamed.append(version)
        steps.append("rename_output")
        return tmp_path / f"EasyQC-v{version}"

    monkeypatch.setattr(build_script, "rename_output", rename)

    def fake_run(command: list[str], **kwargs) -> subprocess.CompletedProcess[str]:
        environments.append(kwargs["env"])
        return subprocess.CompletedProcess(command, 0)

    monkeypatch.setattr(build_script.subprocess, "run", fake_run)
    return _LegacyBuild(environments, renamed, steps)


def _forget_scripts_package(monkeypatch: pytest.MonkeyPatch) -> None:
    """Makes ``scripts`` unimportable, as in a checkout without ``scripts/``."""
    for name in [name for name in sys.modules if name.split(".")[0] == "scripts"]:
        monkeypatch.delitem(sys.modules, name)
    monkeypatch.setattr(
        sys,
        "path",
        [
            entry
            for entry in sys.path
            if not (Path(entry or ".").resolve() / "scripts").is_dir()
        ],
    )
    assert importlib.util.find_spec("scripts") is None, "scripts is still importable"


def test_legacy_build_without_version_takes_the_product_version_of_its_checkout(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys
) -> None:
    build = _legacy_build(
        monkeypatch, tmp_path, _checkout(tmp_path / "checkout", _declaring("3.4.5"))
    )

    build.run([])

    assert build.renamed == ["3.4.5"]
    assert [environment.get(VERSION_ENV) for environment in build.environments] == [
        "3.4.5"
    ]
    assert "版本:   v3.4.5\n" in capsys.readouterr().out


def test_legacy_build_without_version_names_the_repository_product_version(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    build = _legacy_build(monkeypatch, tmp_path, EASYQC_ROOT)
    product_version = read_product_version(EASYQC_ROOT)

    build.run([])

    assert build.renamed == [product_version]
    assert [environment.get(VERSION_ENV) for environment in build.environments] == [
        product_version
    ]


def test_caller_environment_cannot_supply_the_product_version(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(VERSION_ENV, "9.9.9")
    build = _legacy_build(
        monkeypatch, tmp_path, _checkout(tmp_path / "checkout", _declaring("3.4.5"))
    )

    build.run([])

    assert build.environments[0].get(VERSION_ENV) == "3.4.5"


def test_run_pyinstaller_passes_no_product_version_when_given_none(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(VERSION_ENV, "9.9.9")
    monkeypatch.setattr(build_script, "SYSTEM", "Darwin")
    observed: list[dict[str, str | None]] = []

    def fake_run(command, **kwargs) -> subprocess.CompletedProcess[str]:
        observed.append({name: kwargs["env"].get(name) for name in (VERSION_ENV,)})
        return subprocess.CompletedProcess(command, 0)

    monkeypatch.setattr(build_script.subprocess, "run", fake_run)
    build_script.run_pyinstaller(
        None,
        python_executable=Path("/exact/python"),
        source_root=_checkout(tmp_path / "source", ""),
        work_path=tmp_path / "work",
        dist_path=tmp_path / "dist",
    )

    assert observed == [{VERSION_ENV: None}]


def test_explicit_version_is_used_as_given(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys
) -> None:
    """An explicit ``--version`` is used as given; nothing compares it.

    D30 is still waiting for the user.  This pins the current behaviour (the
    ticket's option B) — 9.9.9 overrides the 3.4.5 the checkout declares, for
    the output name, the completion message and the spec alike.  Should the
    user choose option A (explicit must equal the product version), this is
    the test to turn around.
    """
    build = _legacy_build(
        monkeypatch, tmp_path, _checkout(tmp_path / "checkout", _declaring("3.4.5"))
    )

    build.run(["--version", "9.9.9"])

    assert build.renamed == ["9.9.9"]
    assert [environment.get(VERSION_ENV) for environment in build.environments] == [
        "9.9.9"
    ]
    assert "版本:   v9.9.9\n" in capsys.readouterr().out


def test_explicit_version_equal_to_the_product_version_behaves_like_no_version(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    product_version = read_product_version(EASYQC_ROOT)
    build = _legacy_build(monkeypatch, tmp_path, EASYQC_ROOT)

    build.run(["--version", product_version])

    assert build.renamed == [product_version]
    assert [environment.get(VERSION_ENV) for environment in build.environments] == [
        product_version
    ]


def _tree(root: Path) -> dict[str, bytes]:
    """Map every regular file below ``root`` to its bytes."""
    return {
        str(path.relative_to(root)): path.read_bytes()
        for path in sorted(root.rglob("*"))
        if path.is_file() and not path.is_symlink()
    }


# L-41（T64）：--version 原样拼进 rename_output 的目标路径，而那里对已存在的目标先 rmtree。
# 显式版本号照旧不与产品版本比较（D30），只是不能带斜杠、空格之类。
@pytest.mark.parametrize(
    "version",
    ["1.0/../../tmp", "../x", "1.2.0 beta", " 1.2.0", "", ".1.2.0", "v1.2.0\n", "版本"],
)
def test_legacy_build_rejects_an_explicit_version_that_is_not_a_plain_version(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys, version: str
) -> None:
    build = _legacy_build(
        monkeypatch, tmp_path, _checkout(tmp_path / "checkout", _declaring("3.4.5"))
    )
    # dist 里已有的产物：中止时一个字节都不动。
    previous = (
        tmp_path / "dist" / f"EasyQC-v3.4.5-{build_script.OS_LABEL}-{build_script.ARCH}"
    )
    previous.mkdir(parents=True)
    (previous / "EasyQC").write_text("previous build\n", encoding="utf-8")
    before = _tree(tmp_path)

    with pytest.raises(SystemExit) as stop:
        build.run(["--version", version])

    assert stop.value.code == 1
    assert "--version" in capsys.readouterr().out
    # 没有交给 PyInstaller，也没有走到改名。
    assert build.environments == []
    assert build.renamed == []
    assert build.steps == []
    assert _tree(tmp_path) == before


def test_legacy_build_rejects_an_invalid_version_before_cleaning(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys
) -> None:
    """``--clean`` must not have removed the previous build products yet."""
    build = _legacy_build(
        monkeypatch, tmp_path, _checkout(tmp_path / "checkout", _declaring("3.4.5"))
    )
    previous = (
        tmp_path / "dist" / f"EasyQC-v3.4.5-{build_script.OS_LABEL}-{build_script.ARCH}"
    )
    previous.mkdir(parents=True)
    (previous / "EasyQC").write_text("previous build\n", encoding="utf-8")
    work = tmp_path / "build"
    work.mkdir()
    (work / "leftover.txt").write_text("work files\n", encoding="utf-8")
    before = _tree(tmp_path)

    with pytest.raises(SystemExit) as stop:
        build.run(["--clean", "--version", "../x"])

    assert stop.value.code == 1
    assert "--version" in capsys.readouterr().out
    assert _tree(tmp_path) == before
    assert work.is_dir()


@pytest.mark.parametrize("version", ["1.2.0", "1.2.0-beta.1+build"])
def test_legacy_build_accepts_an_explicit_version_made_of_safe_characters(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, version: str
) -> None:
    build = _legacy_build(
        monkeypatch, tmp_path, _checkout(tmp_path / "checkout", _declaring("3.4.5"))
    )

    build.run(["--version", version])

    assert build.renamed == [version]
    assert [environment.get(VERSION_ENV) for environment in build.environments] == [
        version
    ]


def test_unvalidated_version_cannot_reach_rename_output(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The real ``rename_output`` stays in place for this one run.

    Handed ``1.0/../../tmp`` it aims at ``<dist>/EasyQC-v1.0/../../tmp-<os>-<arch>``,
    a directory beside ``dist``, removes it and moves the artifact there; a
    stale ``EasyQC-v1.0`` directory inside ``dist`` is what lets the ``..``
    resolve.  ``main`` has to stop before any of that.
    """
    real_rename_output = build_script.rename_output
    build = _legacy_build(
        monkeypatch, tmp_path, _checkout(tmp_path / "checkout", _declaring("3.4.5"))
    )
    monkeypatch.setattr(build_script, "rename_output", real_rename_output)
    artifact = tmp_path / "dist" / "EasyQC"
    artifact.mkdir(parents=True)
    (artifact / "EasyQC").write_text("fresh build\n", encoding="utf-8")
    (tmp_path / "dist" / "EasyQC-v1.0").mkdir()
    beside_dist = tmp_path / f"tmp-{build_script.OS_LABEL}-{build_script.ARCH}"
    beside_dist.mkdir()
    (beside_dist / "keep.txt").write_text("not ours\n", encoding="utf-8")
    before = _tree(tmp_path)

    with pytest.raises(SystemExit) as stop:
        build.run(["--version", "1.0/../../tmp"])

    assert stop.value.code == 1
    assert build.environments == []
    assert _tree(tmp_path) == before


def test_legacy_build_aborts_when_the_product_version_cannot_be_imported(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys
) -> None:
    _forget_scripts_package(monkeypatch)
    build = _legacy_build(
        monkeypatch, tmp_path, _checkout(tmp_path / "checkout", _declaring("3.4.5"))
    )

    with pytest.raises(SystemExit) as stop:
        build.run([])

    output = capsys.readouterr().out
    assert stop.value.code == 1
    assert ABORT_MESSAGE in output
    assert "scripts.build_native_installer" in output
    # No literal stands in for the version, and nothing was built or renamed.
    assert "1.0.0" not in output
    assert "打包完成" not in output
    assert build.environments == []
    assert build.renamed == []
    assert build.steps == []


def test_legacy_build_aborts_when_the_checkout_declares_no_single_version(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys
) -> None:
    twice = 'EASYQC_VERSION = "3.4.5"\nEASYQC_VERSION = "3.4.6"\n'
    build = _legacy_build(
        monkeypatch, tmp_path, _checkout(tmp_path / "checkout", twice)
    )

    with pytest.raises(SystemExit) as stop:
        build.run([])

    output = capsys.readouterr().out
    assert stop.value.code == 1
    assert ABORT_MESSAGE in output
    assert "1.0.0" not in output
    assert build.environments == []
    assert build.renamed == []
    assert build.steps == []


def _release_fixtures() -> ModuleType:
    """``tests/test_packaging_tools/test_candidate_build.py``: its release-path fixtures."""
    path = EASYQC_ROOT / "tests" / "test_packaging_tools" / "test_candidate_build.py"
    name = path.stem
    module = sys.modules.get(name)
    if module is None or Path(module.__file__).resolve() != path:
        spec = importlib.util.spec_from_file_location(name, path)
        assert spec is not None and spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return module


def test_release_build_hands_the_release_version_to_the_spec_environment(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fixtures = _release_fixtures()
    validated = fixtures._validated_inputs(tmp_path)
    real_pyinstaller = build_script.run_pyinstaller
    fixtures._install_mock_build(monkeypatch)
    monkeypatch.setattr(build_script, "run_pyinstaller", real_pyinstaller)

    # The approved cursor library is not available to a test.  Keep the real
    # run_pyinstaller satisfied on the Linux target: report the library under
    # the sysroot it insists on, and skip its ELF check.
    def verified_under_sysroot(_deb, *, build_root=None):
        sysroot = Path(build_root) / "linux-cursor-sysroot"
        return build_script.VerifiedLinuxCursorRuntime(
            sysroot / build_script.LINUX_CURSOR_SONAME, sysroot / "copyright"
        )

    monkeypatch.setattr(build_script, "verify_linux_cursor_deb", verified_under_sysroot)
    monkeypatch.setattr(
        build_script, "_verify_cursor_runtime_files", lambda _runtime: None
    )
    environments: list[dict[str, str]] = []

    def pyinstaller_outputs(command: list[str], **kwargs) -> subprocess.CompletedProcess[str]:
        environments.append(kwargs["env"])
        work = Path(command[command.index("--workpath") + 1]) / "easyqc"
        for name in fixtures.REQUIRED_TOCS:
            fixtures._write(work / name, f"{name}\n".encode())
        fixtures._write(work / "warn-easyqc.txt", b"fixture warning\n")
        artifact = Path(command[command.index("--distpath") + 1]) / "EasyQC"
        fixtures._write(artifact / "EasyQC", b"fixture executable\n").chmod(0o755)
        return subprocess.CompletedProcess(command, 0)

    monkeypatch.setattr(build_script.subprocess, "run", pyinstaller_outputs)

    receipt = build_script.build_candidate(validated, tmp_path / "packet")

    assert receipt.status == "PASS"
    assert [environment.get(VERSION_ENV) for environment in environments] == [
        validated.bundle.version
    ]
