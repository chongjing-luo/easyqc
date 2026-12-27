"""The example modules of the documentation as module files, for one system.

viewer_modules.json is the one place where the commands are kept. The blocks of
code in chapter 6 of the documentation are the same, word for word; a test of the
repository compares them. A command is either one text, the same on Linux, macOS
and Windows, or one text for each system. No Qt here: the project builder of the
repository uses this too.
"""

import json
from pathlib import Path

MODULES = json.loads((Path(__file__).parent / "viewer_modules.json").read_text(encoding="utf-8"))
# The name of the constant that holds the program, where it is not the program's own name.
CONSTANT_OF = {"mricrogl": "mricrogl_dir"}


def command(spec: dict, system: str) -> str:
    """The command of a module on ``linux``, ``mac`` or ``windows``."""

    code = spec["code"]
    return code if isinstance(code, str) else code[system]


def constants(data: str, examples: str) -> dict[str, str]:
    """The constants that the commands use, except the programs."""

    return {
        "data_dir": data,
        "bids_dir": "${data_dir}/BIDS",
        "ccs_dir": "${data_dir}/CCS_DIR",
        "subjects_dir": "${data_dir}/SUBJECTS_DIR",
        "hcp_dir": "${data_dir}/HCP_DIR",
        "sfc_dir": "${data_dir}/SFC",
        "surfmodalL": "${data_dir}/surfmodels/S1200.L.inflated_MSMAll.32k_fs_LR.surf.gii",
        "surfmodalR": "${data_dir}/surfmodels/S1200.R.inflated_MSMAll.32k_fs_LR.surf.gii",
        "TEMPLATE_SCENE": "${hcp_dir}/001/MNINonLinear/Results/rest/template.scene",
        "TEMPLATE_SFC": "${hcp_dir}/001/MNINonLinear/Results/rest/template_sfc.scene",
        "tracts_dir": f"{examples}/tracts",
        "reports_dir": f"{examples}/reports",
        "pictures_dir": f"{examples}/reports/figures",
    }


def module_file(spec: dict, system: str) -> dict:
    """The module as a file, as EasyQC exports and imports it."""

    return {
        "name": spec["name"], "label": spec["label"], "rater": "rater1", "easyqcid": None,
        "watch_mode": False, "tags": {"1": {"label": "needreview", "value": False}},
        "scores": {"1": {"label": "quality", "num": "0,1,2,3", "num_": "0,1,2,3", "value": None}},
        "code": command(spec, system), "interper": spec["mode"], "control": True,
        "select_filter": None, "showing": True,
        "qc_filter": {"schema_version": 1, "group_join": "all", "groups": [{
            "group_id": "group-1", "join": "all", "conditions": [{
                "column": "mod", "operator": "==", "value": spec["items"],
                "condition_id": "filter-1", "enabled": True}]}]},
        "code_exe": None, "time": None, "notes": None, "button": {},
    }
