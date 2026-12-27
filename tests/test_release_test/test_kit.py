"""The test kit, the example projects and the documentation say the same.

release_test/kit/viewer_modules.json holds every viewer command once. The
documentation shows these commands, the example projects contain them, and the
kit runs them on the three systems. The example of the article is the same: its
constants, commands and code are in release_test/kit/case, and chapter 2 of the
manual shows them. So what the documentation says is what was tested; this file
keeps it that way.
"""

from __future__ import annotations

import csv
import hashlib
import importlib.util
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import zipfile

import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[2]
KIT = ROOT / "release_test" / "kit"
sys.path[:0] = [str(KIT), str(ROOT / "release_test")]

import compare  # noqa: E402
import module_files  # noqa: E402

from core.app_services import build_app_services  # noqa: E402
from core.code_executor import CodeExecutor, validate_module_command_template  # noqa: E402

SYSTEMS = {"linux": "Linux", "mac": "Darwin", "windows": "Windows"}
PLACEHOLDER = re.compile(r"\$?\{([A-Za-z_]\w*)\}")


def _blocks(page: str) -> list[str]:
    text = (ROOT / "docs/manual" / page).read_text(encoding="utf-8")
    return re.findall(r"^```\w+\n(.*?)\n```$", text, flags=re.M | re.S)


def _as_shown(code: str) -> str:
    """The program of a temporary script stands beside the code, not in it."""

    return code.split("\n", 1)[1] if code.startswith("SCRIPT") else code


@pytest.mark.parametrize("language", ["zh-CN", "en"])
def test_the_documentation_shows_every_command_that_is_tested(language: str) -> None:
    shown = _blocks(f"{language}/06-viewers.md")
    missing = []
    for spec in module_files.MODULES:
        if spec.get("only_for_time") or spec["name"] == "mricrogl_4_mosaic":
            continue  # a variant without -style Fusion; one line that replaces another
        for system in SYSTEMS:
            if _as_shown(module_files.command(spec, system)) not in shown:
                missing.append((spec["name"], system))
    assert missing == []
    mosaic = next(spec for spec in module_files.MODULES if spec["name"] == "mricrogl_4_mosaic")
    assert mosaic["code"].splitlines()[-1] in shown


@pytest.mark.parametrize("language", ["zh-CN", "en"])
def test_the_example_chapter_is_the_case_that_is_tested(language: str) -> None:
    page = (ROOT / "docs/manual" / language / "02-isyb-example.md").read_text(encoding="utf-8")
    found = re.findall(r"^( *)```\w+\n(.*?)\n *```$", page, flags=re.M | re.S)
    shown = [re.sub(rf"(?m)^{indent}", "", code) for indent, code in found]
    case = KIT / "case"
    files = [*case.glob("commands/*/*.txt"), case / "passQC.py"]
    assert len(files) == 13
    for file in files:
        assert file.read_text(encoding="utf-8").rstrip("\n") in shown, file
    for name, value in json.loads((case / "constants.json").read_text(encoding="utf-8")).items():
        assert f"| `{name}` | `{value}` |" in page, name


@pytest.mark.parametrize("system", SYSTEMS)
def test_every_command_can_be_saved_and_split_on_its_system(system: str) -> None:
    known = set(module_files.constants("/data", "/examples")) | {
        module_files.CONSTANT_OF.get(spec["program"], spec["program"]) for spec in module_files.MODULES
    } | {"wsl_data_dir", "sub", "moddir", "easyqcid", "path2file", "filename"}
    for spec in module_files.MODULES:
        code = module_files.command(spec, system)
        assert set(PLACEHOLDER.findall(code)) <= known, spec["name"]
        validate_module_command_template(code, spec["mode"])
        if spec["mode"] == "direct" and not code.startswith("SCRIPT"):
            filled = PLACEHOLDER.sub(lambda match: f"C:/{match[1]}", code)
            parts = CodeExecutor(system=SYSTEMS[system]).split_command(filled)
            assert len(parts) >= 2 and "\\" not in parts, spec["name"]


def test_windows_commands_use_nothing_that_windows_lacks() -> None:
    for spec in module_files.MODULES:
        code = module_files.command(spec, "windows")
        assert not re.search(r"\bsed\b|xdg-open|\$\(", code), spec["name"]
        if spec["program"] in ("freeview", "fsleyes"):
            assert code.startswith("wsl.exe -- bash -lic ") and code.count('"') == 2, spec["name"]


def _run(script: str, *arguments: object) -> None:
    subprocess.run([sys.executable, str(ROOT / "release_test" / script), *map(str, arguments)],
                   check=True, capture_output=True)


def _files(folder: Path) -> dict[str, bytes]:
    return {path.relative_to(folder).as_posix(): path.read_bytes() for path in folder.rglob("*") if path.is_file()}


@pytest.fixture(scope="module")
def projects(tmp_path_factory: pytest.TempPathFactory) -> Path:
    out = tmp_path_factory.mktemp("projects")
    _run("build_projects.py", "--output-dir", out)
    return out


def test_the_projects_open_and_have_the_same_content_on_every_system(projects: Path, tmp_path: Path) -> None:
    lists, fields = [], []
    for system in SYSTEMS:
        config = build_app_services(tmp_path / f"{system}.json").configuration_service
        for name, modules in (("ISYB", 4), ("viewers", None)):
            folder = tmp_path / f"easyqc_{name}_{system}"
            shutil.copytree(projects / folder.name, folder)  # opening it writes into its journal
            config.import_project(folder)
            config.load_project(name)
            found = config.modules()
            assert len(found) == (modules or sum(not m.get("only_for_time") for m in module_files.MODULES))
        config.load_project("ISYB")
        lists.append(config.subjects())
        fields.append([(m.name, [s.label for s in m.scores.values()], [t.label for t in m.tags.values()]) for m in config.modules()])
    assert fields[0] == fields[1] == fields[2]
    pd.testing.assert_frame_equal(lists[0], lists[1])
    pd.testing.assert_frame_equal(lists[0], lists[2])


def test_the_projects_can_be_published_with_the_data(projects: Path, tmp_path: Path) -> None:
    assert {path.name for path in projects.iterdir()} == {
        f"easyqc_{name}_{system}" for name in ("ISYB", "viewers") for system in SYSTEMS
    }
    for path in projects.rglob("*"):
        assert path.is_file() or any(path.iterdir()), path  # git and the archive keep no empty folder
        assert path.name != "journal.json" and path.suffix != ".lock", path
    for name, content in _files(projects).items():
        assert str(Path.home()).encode() not in content and b"/tmp/" not in content, name
    # Made again from the same source, nothing differs: a new version of the data lists real changes only.
    _run("build_projects.py", "--output-dir", tmp_path)
    assert _files(tmp_path) == _files(projects)


def test_the_kit_says_what_it_belongs_to_and_holds_nothing_of_this_computer(tmp_path: Path) -> None:
    _run("build_kit.py", "--output-dir", tmp_path, "--source-revision", "abc")
    packed = next(tmp_path.glob("*.zip"))
    zipfile.ZipFile(packed).extractall(tmp_path / "ISYB")
    inside = next((tmp_path / "ISYB").iterdir())
    kit = json.loads((inside / "kit.json").read_text("utf-8"))
    assert kit["source_revision"] == "abc" and inside.name == f"easyqc_test_{kit['version']}"
    assert packed.name == f"EasyQC-{kit['version']}-test-kit.zip"
    assert (inside / "run_test.py").is_file() and not list(inside.rglob("__pycache__"))
    for name, content in _files(inside).items():
        assert str(Path.home()).encode() not in content, name
    digest = hashlib.sha256(packed.read_bytes()).hexdigest()
    assert (tmp_path / "SHA256SUMS").read_text("utf-8") == f"{digest}  {packed.name}\n"


def test_the_version_of_fsleyes_is_not_that_of_the_fsl_folder(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _run("build_kit.py", "--output-dir", tmp_path)
    zipfile.ZipFile(next(tmp_path.glob("*.zip"))).extractall(tmp_path)
    spec = importlib.util.spec_from_file_location("kit_run_test", next(tmp_path.glob("*/run_test.py")))
    run_test = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(run_test)
    monkeypatch.setattr(run_test, "SYSTEM", "linux")
    warning = "/opt/FSL/6.0.7.17/lib/python3.12/site-packages/requests/__init__.py:113: RequestsDependencyWarning\n"
    for said in (warning + "fsleyes/FSLeyes version 1.13.0", "FSLeyes version 1.13.0"):
        monkeypatch.setattr(run_test, "ask", lambda *_command, said=said: said)
        assert run_test.version_of("fsleyes", "/opt/FSL/6.0.7.17/bin/fsleyes") == "1.13.0"


def _computer(folder: Path, system: str, seconds: float, moment: str, score: str = "3") -> Path:
    (folder / "exported").mkdir(parents=True)
    run = {"item": "001", "window": 1.0, "ready": seconds, "pictures": ["V_a_001.png"]}
    step = {"id": "C01", "title": "New project", "result": "pass"}
    (folder / "results.json").write_text(json.dumps({
        "easyqc": "1.0", "date": "2026-01-01", "computer": {"system": system}, "start_seconds": [3.0, 1.0, 2.0],
        "programs": {"mrview": {"path": "x", "version": "3"}, "itksnap": {"path": "", "version": ""}},
        "steps": {"C01": step}, "case": {}, "viewers": {"a": {"runs": [run]}},
    }), encoding="utf-8")
    with open(folder / "judgement.csv", "w", encoding="utf-8-sig", newline="") as handle:
        csv.writer(handle).writerows([["picture", compare.VERDICT, "remark"], ["V_a_001.png", "fail", "black window"]])
    (folder / "exported/case_results.csv").write_text(f"easyqcid,score,saved\n001,{score},{moment}\n", encoding="utf-8")
    return folder


def test_the_comparison_shows_failures_and_differences(tmp_path: Path) -> None:
    first = compare.Results(_computer(tmp_path / "a", "macOS 15.5", 2.0, "2026-01-01 10:00:00"))
    same = compare.Results(_computer(tmp_path / "b", "Windows 11", 4.0, "2026-01-02 11:11:11"))
    other = compare.Results(_computer(tmp_path / "c", "Ubuntu 24.04", 3.0, "2026-01-02 11:11:11", score="2"))
    text = compare.report([first, same, other])

    assert "| a | 2.0 | fail | 4.0 | fail | 3.0 | fail |" in text
    assert "| itksnap | not tested | not tested | not tested |" in text
    assert "3.00 / 1.50" in text
    assert "- Windows and macOS: the same" in text and "- Linux and macOS: DIFFERENT" in text
    assert "- Windows, pictures V_a_001: black window" in text
