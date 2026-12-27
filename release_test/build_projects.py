#!/usr/bin/env python3
"""Make the example projects of the data set ISYB, for Linux, macOS and Windows.

    python release_test/build_projects.py --output-dir DIR

    DIR/easyqc_ISYB_<system>      the example of the article
    DIR/easyqc_viewers_<system>   every command of chapter 6 of the documentation

The folders belong into ISYB, next to BIDS, and are published with the data
(github.com/chongjing-luo/easyqc-isyb), not with EasyQC. They are made with
EasyQC's own services from the commands in kit/, the ones that the documentation
shows and that are tested. The same source gives the same files.
"""

import argparse
import json
import logging
import os
import shutil
import sys
import tempfile
import uuid
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
KIT = HERE / "kit"
sys.path[:0] = [str(ROOT), str(KIT)]
# EasyQC starts a log when it is imported; it must not go into the log of the user.
os.environ["EASYQC_LOG_DIR"] = tempfile.mkdtemp(prefix="easyqc_build_projects_")

import pandas as pd  # noqa: E402

from core.app_services import build_app_services  # noqa: E402
from module_files import MODULES, constants, module_file  # noqa: E402

SYSTEMS = ("linux", "mac", "windows")
EXAMPLES = "{project_dir}/../viewer_examples"
# Where the programs usually are. The constants page of a project shows them.
PROGRAMS = {
    "linux": {
        "mricrogl_dir": "/opt/MRIcroGL/MRIcroGL", "wb_view": "wb_view", "fsleyes": "fsleyes",
        "itksnap": "itksnap", "mrview": "mrview", "surfice": "/opt/Surf_Ice/surfice",
        "dsi_studio": "dsi_studio", "browser": "firefox", "python": "python3",
    },
    "mac": {
        "mricrogl_dir": "/Applications/MRIcroGL.app/Contents/MacOS/MRIcroGL",
        "wb_view": "/Applications/workbench/bin_macosxub/wb_view", "fsleyes": "fsleyes",
        "itksnap": "/Applications/ITK-SNAP.app/Contents/MacOS/ITK-SNAP",
        "mrview": "/Applications/mrtrix3/bin/mrview",
        "surfice": "/Applications/Surfice/surfice.app/Contents/MacOS/surfice",
        "dsi_studio": "/Applications/dsi_studio.app/Contents/MacOS/dsi_studio",
        "browser": "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome", "python": "python3",
    },
    "windows": {
        "mricrogl_dir": "C:/MRIcroGL/MRIcroGL.exe", "wb_view": "C:/workbench/bin_windows64/wb_view.exe",
        "wsl_data_dir": "/mnt/c/ISYB", "itksnap": "C:/Program Files/ITK-SNAP 4.6/bin/ITK-SNAP.exe",
        "mrview": "C:/msys64/mingw64/bin/mrview.exe", "surfice": "C:/Surf_Ice/surfice.exe",
        "dsi_studio": "C:/dsi_studio/dsi_studio.exe",
        "browser": "C:/Program Files/Google/Chrome/Application/chrome.exe", "python": "python",
    },
}
# What the commands of the article need; the rest is only for the viewer examples.
ARTICLE_PROGRAMS = {"linux": ("mricrogl_dir",), "mac": ("mricrogl_dir",),
                    "windows": ("mricrogl_dir", "wb_view", "wsl_data_dir")}


def read(file: Path):
    return json.loads(file.read_text(encoding="utf-8"))


def write(file: Path, value) -> None:
    file.write_text(json.dumps(value, ensure_ascii=False, indent=4) + "\n", encoding="utf-8")


def article_modules(system: str) -> list[dict]:
    """anatomy, anatprep, coregistrationHCP and checkSFC with the commands of this system."""

    case = read(KIT / "case/modules.json")
    first = next(spec for spec in MODULES if spec["name"] == "freeview_1_volume")
    made = []
    for record in read(HERE / "project/modules.json"):
        module = record["module"]
        if module["name"] not in case:  # anatomy: only the image
            if system == "windows":
                module.update(interper=first["mode"], code=first["code"][system])
            made.append(module)
            continue
        groups = {}
        for number, one in enumerate(case[module["name"]]["commands"][system], 1):
            text = (KIT / "case/commands" / system / one["file"]).read_text(encoding="utf-8").rstrip("\n")
            script = one["mode"] == "script"
            groups[str(number)] = {
                "code": f"SCRIPT {one['program']}\n{text}" if script else text,
                "interper": "direct" if script else one["mode"],
            }
        if len(groups) == 1:
            module.update(groups["1"])
        else:
            module["commands"] = groups
        made.append(module)
    return made


def make_project(name: str, target: Path, values: dict, modules: list[dict], ids: dict[str, str]) -> None:
    """A project made by EasyQC itself, without the traces of its making."""

    with tempfile.TemporaryDirectory() as folder:
        state = Path(folder)
        config = build_app_services(state / "projects.json").configuration_service
        config.create_project(name, state / f"easyqc_{name}")
        config.load_project(name)
        config.replace_subjects(pd.read_csv(HERE / "project/list.csv", dtype=str, keep_default_na=False))
        for key, value in values.items():
            config.add_constant(key, value)
        for number, module in enumerate(modules):
            file = state / f"{number}.json"
            write(file, module)
            config.import_module_file(file)
        shutil.copytree(state / f"easyqc_{name}", target, ignore=shutil.ignore_patterns("*.lock", "journal.json"))
    # Every module file keeps its name for ever, so a new version of the data shows what really changed.
    for file in list((target / "modules").glob("*.json")):
        record = read(file)
        record["module_id"] = ids[record["module"]["name"]]
        file.unlink()
        write(target / "modules" / f"{record['module_id']}.json", record)


def finish_article_project(target: Path, system: str) -> None:
    """The link between the ratings, the column passQC, and a few ratings to look at."""

    settings = read(target / "settings_ISYB.json")
    settings["result_associations"] = read(HERE / "project/result_associations.json")
    settings["result_columns"] = [{"names": ["passQC"], "kind": "python",
                                   "source": (KIT / "case/passQC.py").read_text(encoding="utf-8")}]
    write(target / "settings_ISYB.json", settings)
    if system == "linux":  # the ratings were made on Linux
        shutil.copytree(HERE / "project/RatingFiles", target / "RatingFiles", dirs_exist_ok=True)


def build(out: Path) -> list[Path]:
    article = {record["module"]["name"]: record["module_id"] for record in read(HERE / "project/modules.json")}
    shown = [spec for spec in MODULES if not spec.get("only_for_time")]
    viewers = {spec["name"]: str(uuid.uuid5(uuid.NAMESPACE_URL, f"easyqc-isyb/viewers/{spec['name']}")) for spec in shown}
    made = []
    for system in SYSTEMS:
        programs = PROGRAMS[system]
        project = out / f"easyqc_ISYB_{system}"
        make_project("ISYB", project,
                     {**read(KIT / "case/constants.json"), **{n: programs[n] for n in ARTICLE_PROGRAMS[system]}},
                     article_modules(system), article)
        finish_article_project(project, system)
        examples = out / f"easyqc_viewers_{system}"
        make_project("viewers", examples, {**constants("{project_dir}/..", EXAMPLES), **programs},
                     [module_file(spec, system) for spec in shown], viewers)
        made += [project, examples]
    # Neither git nor the archive of the data keeps an empty folder; EasyQC makes them when it needs them.
    for project in made:
        for folder in sorted((path for path in project.rglob("*") if path.is_dir()), reverse=True):
            if not any(folder.iterdir()):
                folder.rmdir()
    return made


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--output-dir", type=Path, required=True, help="the folders must not be there yet")
    given = parser.parse_args()
    logging.disable(logging.CRITICAL)
    given.output_dir.mkdir(parents=True, exist_ok=True)
    for path in build(given.output_dir):
        print(path)
