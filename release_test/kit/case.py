"""The application example of the article (section 3; Supplementary Material S4).

The same project, list, modules, ratings and results on every system. Only the
commands differ where a system needs it (case/commands/<system>). The scores are
given in case/ratings.csv: they test the software and say nothing about the images.
"""

import csv
import json
import shutil
import time
from pathlib import Path

import pandas as pd
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFileDialog, QTableWidgetItem

from tools import (
    DIALOG_SIZE, HERE, MAIN_SIZE, T, Viewing, add_constants, check, condition,
    fill_filter, filter_module, filter_table, formula_column, make_project, master_list, page, picture, press,
    preview_code, python_column, rating_file, result_columns, select,
    settle, the_window, wait, wait_until, write_draft,
)

CASE = HERE / "case"
NAME = "demo_auto"
RATER = "rater1"
# wb_view shows another window until it has read the scene, and says so in its output.
WAIT_FOR = {"coregistrationHCP": "seconds to read Scene"}
# Freeview shows the image, pauses, and then draws the surfaces.
QUIET = {"anatprep": 8.0}
MODULES = json.loads((CASE / "modules.json").read_text(encoding="utf-8"))
PASS_QC = (CASE / "passQC.py").read_text(encoding="utf-8")


def ratings(module: str) -> list[dict]:
    with open(CASE / "ratings.csv", encoding="utf-8", newline="") as handle:
        return [row for row in csv.DictReader(handle) if row["module"] == module]


def project() -> dict:
    """S4.2, step 1: the project lies in the folder of the example data."""

    folder = Path(T.settings["data"])
    shutil.rmtree(folder / f"easyqc_{NAME}", ignore_errors=True)
    make_project(NAME, folder)
    check((folder / f"easyqc_{NAME}").is_dir(), "no project folder")
    return {"picture": picture(T.main, "C01_project", MAIN_SIZE)}


def constants() -> dict:
    values = json.loads((CASE / "constants.json").read_text(encoding="utf-8"))
    values["mricrogl_dir"] = T.settings["programs"].get("mricrogl", "MRIcroGL")
    if T.system == "windows":
        for name in ("wb_view", "wsl_data_dir"):
            values[name] = T.settings["programs"].get(name, name)
    add_constants(values)
    return {"picture": picture(T.main, "C02_constants"), "count": len(values)}


def items() -> dict:
    """S4.2, steps 3 to 5: BIDS folder, new field ``moddir``, master list."""

    started = time.monotonic()
    preview_code("ReadFromBIDS")
    seconds = time.monotonic() - started
    check(len(T.importer.draft) == 10, f"{len(T.importer.draft)} items instead of 10")
    first = picture(T.main, "C03_import_code")
    window = T.importer.open_preview_window() or the_window("Preview")
    second = picture(window, "C03_preview_window", DIALOG_SIZE)
    third = formula_column(T.importer.open_derived_column_dialog, "moddir",
                           'IF([mod] = "func", [task], "anat")', "C04_new_field")
    window.close()
    write_draft("replace")
    table = master_list().set_index("easyqcid")
    check(len(table) == 10, f"{len(table)} rows in the master list")
    check(table.loc["001_anat01", "moddir"] == "anat" and table.loc["001_rest01", "moddir"] == "rest",
          "moddir is wrong")
    check(str(table.loc["001_anat01", "sub"]) == "001", "001 lost its zeros")
    page("list")
    return {"pictures": [first, second, third, picture(T.main, "C05_master_list")],
            "times": {"read_bids_folder": round(seconds, 2)}}


def module(name: str):
    """S4.3: name, rater, rating fields, tags, criteria, then the commands."""

    def make() -> dict:
        given, config = MODULES[name], T.config
        page("modules")
        check(config.add_module(name, name), config.error_text)
        settle()
        config.select_module(name)
        settle()
        config.module_rater.setText(RATER)
        table = config.score_table
        while table.rowCount() < len(given["fields"]):
            press(config.add_score_button)
        while table.rowCount() > len(given["fields"]):
            table.removeRow(table.rowCount() - 1)
        for row, label in enumerate(given["fields"]):
            table.setItem(row, 0, QTableWidgetItem(label))
            table.setItem(row, 1, QTableWidgetItem(given["options"]))
        config.tag_editor.set_tags(given["tags"])
        wait(0.1)
        press(config.save_module_button)
        settle()
        check(not config.error_text, config.error_text)
        column, operator, value = given["criterion"]
        made = [filter_module(name, condition(column, operator, value), f"C_{name}_criterion")]
        made += [write_command(name, number, one)
                 for number, one in enumerate(given["commands"][T.system], 1)]
        T.config.select_module(name)
        settle()
        made.append(picture(T.main, f"C_{name}_module", MAIN_SIZE))
        stored = next(m for m in config.configuration.modules() if m.name == name)
        check([s.label for s in stored.scores.values()] == given["fields"], "wrong rating fields")
        check([t.label for t in stored.tags.values()] == given["tags"], "wrong tags")
        check(len(stored.commands or {"1": stored.code}) == len(given["commands"][T.system]), "wrong number of commands")
        return {"pictures": made}

    return make


def write_command(module_name: str, number: int, one: dict) -> str:
    """One launch command, written in the debug window."""

    dialog = T.config.command_editor.open_new_group_debug()
    wait(0.3)
    dialog.resize(DIALOG_SIZE)
    select(dialog.mode_combo, one["mode"])
    if one["mode"] == "script":
        select(dialog.language_combo, one["language"])
        dialog.program_edit.setText(one["program"])
    text = (CASE / "commands" / T.system / one["file"]).read_text(encoding="utf-8").rstrip("\n")
    dialog.code_edit.setPlainText(text)
    wait(0.5)
    dialog.refresh_result()
    expanded = dialog.result_edit.toPlainText()
    check("${" not in expanded and expanded.strip(), f"not all placeholders are replaced: {expanded[:200]}")
    made = picture(dialog, f"C_{module_name}_command_{number}")
    press(dialog.apply_button)
    settle()
    wait(0.2)
    check(T.config.command_editor.debug_window() is None, "the command was not taken over")
    return made


def rate(name: str):
    """S4.4: open every item in the viewers, rate it, save, next."""

    def run() -> dict:
        given = ratings(name)
        viewing = Viewing(name, f"C_{name}", WAIT_FOR.get(name, ""), QUIET.get(name, 3.0))
        space = viewing.space
        made = []
        viewing.open(space.open_current_viewer)
        for number, row in enumerate(given):
            item = viewing.controller.workflow.current_easyqcid
            check(item == row["easyqcid"], f"{item} instead of {row['easyqcid']}")
            for key, score in enumerate(row["scores"].split(), 1):
                press(space.score_buttons[str(key)][score])
            if row["tag"]:
                box = next(b for b in space.tag_boxes.values() if b.text() == row["tag"])
                box.click()
            if row["note"]:
                space.notes_edit.setPlainText(row["note"])
            if number in (0, 2):
                made.append(picture(viewing.controller, f"C_{name}_qc_window_{number + 1}"))
            if number < len(given) - 1:
                viewing.open(lambda: press(space.save_next_button))
            else:
                press(space.save_button)
            wait_until(lambda: rating_file(name, RATER, item).exists(), f"{item} is not saved")
        done = viewing.close(in_wsl="freeview" if T.system == "windows" and name == "anatprep" else "")
        T.results["case"][name] = done
        check(all(run["window"] is not None for run in done["runs"]),
              "no viewer window appeared: " + " | ".join(done["messages"]))
        check(not done["left_running"], f"still running after closing: {done['left_running']}")
        return {"pictures": made + [p for run in done["runs"] for p in run["pictures"]]}

    return run


def association() -> dict:
    """S4.5, step 1: the structural ratings shown at the functional items."""

    page("results")
    T.main.refresh_results()
    settle()
    T.main._open_result_associations()
    wait(0.3)
    dialog = T.main.association_dialog
    dialog.resize(DIALOG_SIZE)
    press(dialog.add_button)
    dialog.name_edit.setText("anat")
    for opener, value in ((dialog.source_filter_button, "anat"), (dialog.target_filter_button, "func")):
        press(opener)
        wait(0.2)
        fill_filter(condition("mod", "==", value))
    select(dialog.key_rows[0].source_combo, "sub")
    select(dialog.key_rows[0].target_combo, "sub")
    for column, name in (("score1", "headmotion"), ("score2", "skullstrip"), ("score3", "fsrecon")):
        wanted = f"anatprep.{RATER}.{column}"
        for row in range(dialog.fields_table.rowCount()):
            cell = dialog.fields_table.item(row, 0)
            if cell.data(Qt.ItemDataRole.UserRole) == wanted:
                cell.setCheckState(Qt.CheckState.Checked)
                dialog.fields_table.item(row, 1).setText(name)
                break
        else:
            raise AssertionError(f"no column {wanted}")
    dialog.only_checked_box.setChecked(True)
    made = picture(dialog, "C12_result_association")
    press(dialog.apply_button)
    settle()
    wait(0.3)
    check(T.main.association_dialog is None, "the association window did not accept the rule")
    check({"headmotion", "skullstrip", "fsrecon"} <= result_columns(), "the ratings were not carried over")
    return {"picture": made}


def pass_qc() -> dict:
    """S4.5, step 2: Python code computes ``passQC`` in the results table."""

    page("results")
    made = python_column(T.table.open_derived_column_dialog, PASS_QC, "C13_passQC", results=True)
    check("passQC" in result_columns(), "passQC was not made")
    filter_table(T.table, condition("mod", "==", "func"))
    wait(0.3)
    second = picture(T.main, "C13_results", MAIN_SIZE)
    filter_table(T.table, condition(None))
    return {"pictures": [made, second]}


def export(target: Path) -> float:
    """Press Export… and answer the file window with ``target``."""

    target.parent.mkdir(exist_ok=True)
    target.unlink(missing_ok=True)
    original = QFileDialog.getSaveFileName
    QFileDialog.getSaveFileName = staticmethod(lambda *_a, **_k: (str(target), ""))
    started = time.monotonic()
    try:
        T.table._choose_export_destination()
        wait_until(lambda: target.exists() and not T.table.export_task_controller.busy, f"no {target.name}")
    finally:
        QFileDialog.getSaveFileName = original
    return round(time.monotonic() - started, 2)


def export_table() -> dict:
    """S4.5, step 3; then the CSV is compared with the reference, cell by cell."""

    page("results")
    target = T.out / "exported" / "case_results.csv"
    seconds = export(target)
    differences = compare(target)
    check(not differences, "; ".join(differences[:6]))
    return {"times": {"export": seconds}, "file": "exported/case_results.csv",
            "picture": picture(T.main, "C14_exported")}


def compare(file: Path) -> list[str]:
    """The cells in which an exported table differs from case/expected_results.csv."""

    given = pd.read_csv(file, dtype=str, keep_default_na=False).set_index("easyqcid")
    wanted = pd.read_csv(CASE / "expected_results.csv", dtype=str, keep_default_na=False).set_index("easyqcid")
    missing = [f"no column {name}" for name in wanted.columns if name not in given.columns]
    if missing or list(given.index) != list(wanted.index):
        return missing or [f"items {list(given.index)}"]
    return [f"{item} {name}: {given.loc[item, name]!r} instead of {wanted.loc[item, name]!r}"
            for name in wanted.columns for item in wanted.index
            if given.loc[item, name] != wanted.loc[item, name]]


STEPS = [
    ("C01", "New project", project, "3.1; S4.2"),
    ("C02", "Project constants (Table S3)", constants, "3.1; S4.2"),
    ("C03", "Read the BIDS folder, add moddir, write the master list", items, "3.1; S4.2"),
    ("C06", "Module anatprep", module("anatprep"), "3.2; S4.3"),
    ("C07", "Module coregistrationHCP", module("coregistrationHCP"), "3.3; S4.3"),
    ("C08", "Module checkSFC", module("checkSFC"), "3.4; S4.3"),
    ("C09", "QC with anatprep: MRIcroGL and Freeview", rate("anatprep"), "3.2; S4.4"),
    ("C10", "QC with coregistrationHCP: Connectome Workbench", rate("coregistrationHCP"), "3.3; S4.4"),
    ("C11", "QC with checkSFC: Connectome Workbench", rate("checkSFC"), "3.4; S4.4"),
    ("C12", "Result association", association, "3.5; S4.5"),
    ("C13", "passQC with Python code", pass_qc, "3.5; S4.5"),
    ("C14", "Export as CSV, compared with the reference", export_table, "3.5; S4.5"),
]
