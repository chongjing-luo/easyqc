"""The functions of EasyQC that the article names and its example does not use.

Works on the project of the example (case.py) and on a second project that lies
in a folder whose name has a space and Chinese characters. The commands only
print or wait: no viewer is needed.
"""

import json
import shutil
import time
from pathlib import Path

from models.table_view_state import SortRule
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QInputDialog, QMessageBox, QTableWidgetItem

import case
from tools import (
    DIALOG_SIZE, MAIN_SIZE, PAGES, Answers, T, add_constants, check, children, close_qc,
    condition, fill_filter, filter_module, filter_table, formula_column, left_running, make_project,
    master_list, page, picture, preview_code, press, python_column, rating_file,
    result_columns, select, set_language, settle, shown, the_window, start_qc, wait,
    wait_until, write_draft,
)

SECOND = "functions"
WINDOWS = T.settings["system"] == "windows"
FILES = Path(T.settings["files"])
WORK = Path(T.settings["work"])


def open_project(name: str) -> None:
    if T.main.current_context.project_name != name:
        check(T.main.load_project(name), f"project {name} does not open")
        settle()


def second() -> None:
    open_project(SECOND)


def example() -> None:
    """Open the project of the example; import it if this run did not make it."""

    if case.NAME not in [entry.name for entry in T.config.configuration.project_entries()]:
        page("project")
        check(T.config.import_project(str(Path(T.settings["data"]) / f"easyqc_{case.NAME}")),
              "the project of the example is not there: run the part 'case' first")
        settle()
    open_project(case.NAME)


def simple_module(name: str, fields: dict[str, str], commands=(), *, rater: str = "rater1",
                  tags=("needreview",), leave_open: bool = False) -> None:
    """A module made on the module page; ``commands``: (mode, text, language, program)."""

    config = T.config
    page("modules")
    if name not in {module.name for module in config.configuration.modules()}:
        check(config.add_module(name, name), config.error_text)
        settle()
    config.select_module(name)
    settle()
    config.module_rater.setText(rater)
    table = config.score_table
    while table.rowCount() < len(fields):
        press(config.add_score_button)
    while table.rowCount() > len(fields):
        table.removeRow(table.rowCount() - 1)
    for row, (label, options) in enumerate(fields.items()):
        table.setItem(row, 0, QTableWidgetItem(label))
        table.setItem(row, 1, QTableWidgetItem(options))
    config.tag_editor.set_tags(list(tags))
    config.module_control.setChecked(not leave_open)
    press(config.save_module_button)
    settle()
    check(not config.error_text, config.error_text)
    for mode, text, language, program in commands:
        dialog = config.command_editor.open_new_group_debug()
        wait(0.2)
        select(dialog.mode_combo, mode)
        if mode == "script":
            select(dialog.language_combo, language)
            dialog.program_edit.setText(program)
        dialog.code_edit.setPlainText(text)
        wait(0.4)
        press(dialog.apply_button)
        settle()
        wait(0.2)


def in_out(name: str) -> str:
    """The path of a small file that a command writes, as the system writes paths."""

    return str(WORK / name)


def content(name: str, limit: float = 20.0) -> str:
    """What a command wrote."""

    file = WORK / name
    wait_until(lambda: file.exists() and file.stat().st_size > 0, f"the command wrote no {name}", limit)
    wait(0.2)
    return file.read_text(encoding="utf-8", errors="replace").strip()


# --- 2.1 Project and data preparation ------------------------------------------------


def import_project() -> dict:
    """The finished example of the data package, as a copy."""

    target = WORK / "easyqc_ISYB_linux"
    shutil.rmtree(target, ignore_errors=True)
    shutil.copytree(Path(T.settings["data"]) / "easyqc_ISYB_linux", target)
    page("project")
    check(T.config.import_project(str(target)), T.config.error_text)
    settle()
    check(T.main.load_project("ISYB"), "the imported project does not open")
    settle()
    names = {module.name for module in T.config.configuration.modules()}
    check({"anatprep", "coregistrationHCP", "checkSFC", "anatomy"} <= names, f"modules {names}")
    check(len(master_list()) == 10, "wrong list")
    page("project")
    return {"picture": picture(T.main, "F01_imported_project", MAIN_SIZE)}


def clone_project() -> dict:
    """The clone window: configuration taken over, ratings left out."""

    open_project("ISYB")
    before = len(T.config.configuration.modules())
    page("project")
    T.config._prompt_clone_project()
    wait(0.4)
    dialog = the_window("CloneDialog")
    dialog.name_edit.setText("ISYB_clone")
    dialog.location_edit.setText(str(WORK))
    dialog.refresh_preview()
    wait(0.3)
    made = picture(dialog, "F02_clone")
    dialog._accept_if_valid()
    settle()
    wait(0.5)
    settle()
    open_project("ISYB_clone")
    check(len(T.config.configuration.modules()) == before, "not all modules were cloned")
    check(not list((WORK / "easyqc_ISYB_clone").rglob("*-rater1-*.json")), "ratings were cloned unasked")
    return {"picture": made}


def second_project() -> dict:
    make_project(SECOND, WORK)
    add_constants({"data_dir": T.settings["data"], "subjects_dir": "${data_dir}/SUBJECTS_DIR",
                   "bids_dir": "${data_dir}/BIDS"})
    return {}


def from_file() -> dict:
    """A CSV table, then ages from an Excel table joined by ``sub``."""

    second()
    importer = T.importer
    page("import")
    press(importer.file_mode_button)
    importer.source_path_edit.setText(str(FILES / "qc_list.csv"))
    press(importer.read_preview_button)
    wait_until(lambda: len(importer.draft) == 10, "the CSV file is not read")
    write_draft("replace")
    page("import")
    importer.source_path_edit.setText(str(FILES / "participants.xlsx"))
    press(importer.read_preview_button)
    wait_until(lambda: len(importer.draft) == 5, "the Excel file is not read")
    select(importer.write_mode_combo, "merge_columns")
    select(importer.list_key_combo, "sub")
    select(importer.key_column_combo, "sub")
    settle()
    made = picture(T.main, "F04_merge_excel", MAIN_SIZE)
    write_draft()
    table = master_list().set_index("easyqcid")
    check(len(table) == 10, f"{len(table)} rows")
    check(str(table.loc["001_anat01", "sub"]) == "001", "001 lost its zeros")
    check(table.loc["002_anat01", "group"] == "B" == table.loc["002_rest01", "group"], "wrongly joined")
    return {"picture": made}


def from_folder() -> dict:
    second()
    importer = T.importer
    page("import")
    press(importer.folder_mode_button)
    importer.source_path_edit.setText(str(Path(T.settings["data"]) / "SUBJECTS_DIR"))
    importer.single_column_name.setText("easyqcid")
    press(importer.read_preview_button)
    wait_until(lambda: not importer.draft.empty, "the folder is not read")
    settle()
    made = picture(T.main, "F05_folder", MAIN_SIZE)
    found = sorted(importer.draft["easyqcid"].astype(str))
    clear_draft()
    check(found == ["001", "002", "003", "004", "005"], f"found {found}")
    return {"picture": made}


def clear_draft() -> None:
    with Answers(QMessageBox.StandardButton.Yes):
        press(T.importer.clear_button)
        wait(0.2)


def typed_in() -> dict:
    """New items added to the list later, typed in."""

    second()
    importer = T.importer
    page("import")
    press(importer.text_mode_button)
    importer.single_column_name.setText("easyqcid")
    importer.direct_text_edit.setPlainText("006_anat01, 007_anat01")
    press(importer.read_preview_button)
    wait_until(lambda: len(importer.draft) == 2, "the typed items are not read")
    made = picture(T.main, "F06_direct_input", MAIN_SIZE)
    write_draft("append")
    check(len(master_list()) == 12, f"{len(master_list())} items instead of 12")
    return {"picture": made}


def shell_code() -> dict:
    """Shell code with a project constant, saved as a template and loaded again."""

    second()
    importer = T.importer
    page("import")
    press(importer.code_mode_button)
    editor = importer.code_editor
    editor.set_language("shell")
    code = 'dir /b "${data_dir}\\SUBJECTS_DIR"' if WINDOWS else 'ls "${data_dir}/SUBJECTS_DIR"'
    editor.set_code(code)
    importer.single_column_name.setText("easyqcid")
    importer.read_preview()
    wait_until(lambda: not importer.task_controller.busy and not importer.draft.empty,
               f"no table: {editor.window_status()}")
    settle()
    made = picture(T.main, "F07_shell_code", MAIN_SIZE)
    found = [str(value) for value in importer.draft.iloc[:, 0]]
    check("001" in found and "005" in found, f"found {found}")
    dialog = editor.open_save_dialog()
    dialog.name_edit.setText("list_subjects")
    check(dialog.save(), dialog.error_label.text())
    editor.set_code("")
    scope = next(s for s in editor.store.menu_scopes() if editor.store.find(s, "list_subjects"))
    editor.load_template(editor.store.find(scope, "list_subjects"), scope)
    check(editor.code().strip() == code, "the template is not the code that was saved")
    clear_draft()
    return {"picture": made, "template_stored_for": scope}


def tidy_draft() -> dict:
    """In the draft: filter, sort, delete a field, compute one with Python code."""

    second()
    preview_code("ReadFromBIDS")
    importer = T.importer
    window = importer.open_preview_window() or the_window("Preview")
    window.resize(DIALOG_SIZE)
    made = [python_column(importer.open_derived_column_dialog,
                          'df["path_length"] = df["filename"].str.len()', "F08_python_in_draft")]
    check("path_length" in importer.draft, "the Python code made no field")
    dialog = importer.open_delete_columns_dialog()
    wait(0.3)
    dialog.item_for_column("path_length").setCheckState(Qt.CheckState.Checked)
    with Answers(QMessageBox.StandardButton.Yes):
        press(dialog.delete_button)
        settle()
    wait(0.2)
    check(not shown("DeleteColumns"), "the window stays open after deleting")
    check("path_length" not in importer.draft, "the field was not deleted")
    importer.open_filter_dialog()
    wait(0.2)
    fill_filter(condition("mod", "==", "func"))
    wait(0.2)
    made.append(picture(window, "F08_draft_filtered"))
    importer.apply_preview_sort((SortRule("easyqcid", False),))
    wait(0.2)
    made.append(picture(window, "F08_draft_sorted"))
    model = window.findChildren(type(importer.preview_table))[0].model()
    first = [str(model.index(0, column).data()) for column in range(model.columnCount())]
    check(model.rowCount() == 5, f"{model.rowCount()} rows after filtering")
    check("005_rest01" in first, f"first row after sorting: {first}")
    window.close()
    clear_draft()
    return {"pictures": made}


def python_template() -> dict:
    """In the master list: a field with Python code; the code kept as a template."""

    second()
    page("list")
    dialog = T.master.open_derived_column_dialog() or the_window("DerivedColumnDialog")
    dialog.resize(DIALOG_SIZE)
    dialog.mode_tabs.setCurrentWidget(dialog.python_page)
    code = 'df["is_child"] = pd.to_numeric(df["age"], errors="coerce") < 18'
    dialog.python_page.set_code(code)
    saving = dialog.python_page.open_save_dialog()
    saving.name_edit.setText("is_child")
    check(saving.save(), saving.error_label.text())
    dialog.close()
    wait(0.2)
    dialog = T.master.open_derived_column_dialog() or the_window("DerivedColumnDialog")
    dialog.mode_tabs.setCurrentWidget(dialog.python_page)
    store = dialog.python_page.store
    scope = next(s for s in store.menu_scopes() if store.find(s, "is_child"))
    dialog.python_page.load_template(store.find(scope, "is_child"), scope)
    check(dialog.python_page.code().strip() == code, "the template is not the code that was saved")
    dialog.close()
    made = python_column(T.master.open_derived_column_dialog, code, "F09_python_in_list")
    table = master_list().set_index("easyqcid")
    check(str(table.loc["001_anat01", "is_child"]) == "True", "wrong value")
    check(str(table.loc["002_anat01", "is_child"]) == "False", "wrong value")
    page("list")
    filter_table(T.master, condition("is_child", "==", "True"))
    T.master.apply_sort_rules((SortRule("sub", False),))
    wait(0.2)
    second_picture = picture(T.main, "F09_list_filtered", MAIN_SIZE)
    count = T.master.count_label.text()
    filter_table(T.master, condition(None))
    T.master.apply_sort_rules(())
    check(count.startswith("6 "), f"{count}: 6 rows should be children")
    dialog = T.master.open_delete_columns_dialog()
    wait(0.3)
    dialog.item_for_column("is_child").setCheckState(Qt.CheckState.Checked)
    with Answers(QMessageBox.StandardButton.Yes, QMessageBox.StandardButton.Yes):
        press(dialog.delete_button)
        settle()
        wait(0.3)
    check("is_child" not in master_list().columns, "the field was not deleted")
    return {"pictures": [made, second_picture]}


# --- 2.2 QC task module configuration ---------------------------------------------------


def queue(module: str) -> list[str]:
    controller, _seconds = start_qc(module)
    model = controller.workspace.queue_table.model()
    items = [model.identity_at(row) for row in range(model.rowCount())]
    close_qc(controller)
    return items


def criteria() -> dict:
    """No criteria: all items. A marking field as criterion. The queue follows the list."""

    second()
    simple_module("selection", {"overall": "Poor,Fair,Good"})
    check(len(queue("selection")) == len(master_list()), "without criteria not all items are shown")
    page("list")
    made = [formula_column(T.master.open_derived_column_dialog, "selected",
                           'IF([sub] = "001", "yes", "no")', "F10_marking_field")]
    check(list(master_list()["selected"]).count("yes") == 2, "wrong marks")
    made.append(filter_module("selection", condition("selected", "==", "yes"), "F10_criterion"))
    items = queue("selection")
    stored = next(m for m in T.config.configuration.modules() if m.name == "selection").qc_filter
    check(items == ["001_anat01", "001_rest01"],
          f"queue {items}; stored criterion {stored}; {T.config.error_text}")
    page("list")
    dialog = T.master.open_derived_column_dialog() or the_window("DerivedColumnDialog")
    dialog.mode_tabs.setCurrentWidget(dialog.advanced_page)
    dialog.name_edit.setText("selected")
    dialog.editor.formula_edit.setPlainText('IF([sub] = "001" OR [sub] = "002", "yes", "no")')
    dialog.overwrite_check.setChecked(True)
    wait(0.2)
    press(dialog.preview_button)
    wait_until(lambda: dialog.preview_table.model() is not None
               and dialog.preview_table.model().rowCount() > 0, "no preview")
    with Answers(QMessageBox.StandardButton.Yes, QMessageBox.StandardButton.Yes):
        press(dialog.generate_button)
        settle()
        wait(0.3)
    check(len(queue("selection")) == 4, "the queue does not follow the master list")
    return {"pictures": made}


def modes() -> dict:
    """Shell, direct and temporary-script mode; all commands of a module start together."""

    second()
    shell, direct = in_out("mode_shell.txt"), in_out("mode_direct.txt")
    if WINDOWS:
        commands = [("shell", f'echo ${{easyqcid}}> "{shell}" && echo %EASYQC_TEST_VALUE%>> "{shell}"', "", ""),
                    ("direct", f'cmd.exe /c copy /y "${{data_dir}}\\README.md" "{direct}"', "", "")]
    else:
        commands = [("shell", f'echo "${{easyqcid}}" > "{shell}" && echo "$EASYQC_TEST_VALUE" >> "{shell}"', "", ""),
                    ("direct", f'cp "${{data_dir}}/README.md" "{direct}"', "", "")]
    programs = T.settings["programs"]
    expected = {"mode_shell.txt": "001_anat01\nfrom the terminal", "mode_direct.txt": ""}
    slash = lambda name: in_out(name).replace("\\", "/")  # noqa: E731
    if programs.get("python"):
        commands.append(("script", f'open("{slash("mode_python.txt")}", "w").write("${{easyqcid}} " + str(6 * 7))',
                         "python", programs["python"]))
        expected["mode_python.txt"] = "001_anat01 42"
    if programs.get("rscript"):
        commands.append(("script", f'cat("${{easyqcid}}", 6 * 7, file = "{slash("mode_r.txt")}")',
                         "r", programs["rscript"]))
        expected["mode_r.txt"] = "001_anat01 42"
    if programs.get("matlab"):
        commands.append(("script", f"f = fopen('{slash('mode_matlab.txt')}', 'w'); "
                         "fprintf(f, '%s %d', '${easyqcid}', 6 * 7); fclose(f);",
                         "matlab", programs["matlab"]))
        expected["mode_matlab.txt"] = "001_anat01 42"
    for name in expected:
        (WORK / name).unlink(missing_ok=True)
    simple_module("modes", {"quality": "0,1,2,3"}, commands)
    made = picture(T.main, "F11_modes", MAIN_SIZE)
    controller, _seconds = start_qc("modes", viewer=True)
    seen = {name: content(name, 90 if "matlab" in name else 20).replace("\r", "") for name in expected}
    window = picture(controller, "F11_command_output")
    close_qc(controller)
    wrong = {name: seen[name] for name, text in expected.items()
             if text and "\n".join(line.strip() for line in seen[name].splitlines()) != text}
    check(not wrong, f"wrong output: {wrong}")
    return {"pictures": [made, window], "tested": list(expected)}


def debug_window() -> dict:
    """The expanded command follows what is typed; the output of a run is shown."""

    second()
    page("modules")
    T.config.select_module("modes")
    settle()
    dialog = T.config.command_editor.open_new_group_debug()
    dialog.resize(DIALOG_SIZE)
    select(dialog.mode_combo, "shell")
    dialog.select_entry("002_anat01")
    dialog.code_edit.setPlainText("echo first ${filename}")
    wait(0.8)
    check("sub-002_T1w.nii.gz" in dialog.result_edit.toPlainText(), "the command is not expanded")
    press(dialog.run_button)
    output = lambda: dialog.output_panel.findChildren(type(dialog.result_edit))  # noqa: E731
    wait_until(lambda: dialog.output_panel is not None
               and any("first sub-002" in one.toPlainText() for one in output()), "the output is not shown")
    first = picture(dialog, "F12_debug_output")
    dialog.code_edit.setPlainText("no_such_program ${filename}")
    wait(0.8)
    press(dialog.run_button)
    wait(2.0)
    second_picture = picture(dialog, "F12_debug_error")
    text = " ".join(one.toPlainText() for one in output()) + dialog.status_label.text()
    check("no_such_program" in text, "the error is not shown")
    with Answers(QMessageBox.StandardButton.Yes):
        dialog.close()
        wait(0.4)
    return {"pictures": [first, second_picture]}


def versions() -> dict:
    """Software version and operating system, registered for one command."""

    second()
    page("modules")
    T.config.select_module("modes")
    settle()
    editor = T.config.command_editor
    dialog = editor.open_debug(editor.cards[0])
    dialog.resize(DIALOG_SIZE)
    window = dialog.software_selector.open_dialog()
    window.name_edit.setCurrentText("Test program")
    window.version_edit.setCurrentText("1.2.3")
    window.fill_system()
    system = window.system_edit.currentText()
    made = picture(window, "F13_software_version")
    check(system, "the operating system is not filled in")
    press(window.add_button)
    press(dialog.apply_button)
    settle()
    module = next(m for m in T.config.configuration.modules() if m.name == "modes")
    group = module.commands[min(module.commands)]
    check([(s.name, s.version, s.system) for s in group.software] == [("Test program", "1.2.3", system)],
          f"stored: {group.software}")
    return {"picture": made, "system_as_filled_in": system}


def not_started() -> dict:
    """A wrong program name is reported in the QC window; EasyQC goes on."""

    second()
    simple_module("wrong_program", {"quality": "0,1,2,3"},
                  [("direct", 'no_such_program "${filename}"', "", "")])
    controller, _seconds = start_qc("wrong_program", viewer=True)
    wait(2.0)
    made = picture(controller, "F14_not_started")
    message = controller.workspace.error_text + " " + " ".join(
        label.text() for label in controller.findChildren(type(controller.workspace.error_label))
        if label.isVisible())
    press(controller.workspace.score_buttons["1"]["2"])
    press(controller.workspace.save_button)
    wait_until(lambda: rating_file("wrong_program", "rater1", "001_anat01").exists(), "not saved")
    close_qc(controller)
    check("no_such_program" in message, f"the QC window says {message[-200:]!r}")
    return {"picture": made}


def leave_open() -> dict:
    """The programs of the item before are closed, or left open if the module says so."""

    second()
    program, command = ("PING.EXE", "ping -n 90 127.0.0.1") if WINDOWS else ("sleep", "sleep 90")
    count = lambda: sum(name == program for name in children().values())  # noqa: E731
    found = {}
    for name, stays in (("closes", False), ("stays", True)):
        simple_module(name, {"quality": "0,1,2,3"}, [("direct", command, "", "")], leave_open=stays)
        controller, _seconds = start_qc(name, viewer=True)
        wait_until(lambda: count() == 1, "the program does not run")
        press(controller.workspace.next_button)
        wait(3.0 if WINDOWS else 1.5)
        found[name] = count()
        mine = {pid: one for pid, one in children().items() if one == program}
        close_qc(controller)
        if stays:
            for pid in mine:
                try:
                    __import__("os").kill(pid, 15)
                except OSError:
                    pass
        else:
            rest = left_running(mine)
            check(not rest, f"still running after closing: {rest}")
    check(found == {"closes": 1, "stays": 2}, f"programs running after Next: {found}")
    return {}


def reuse_module() -> dict:
    """Export a module as JSON, import it into another project; keep it as a template."""

    example()
    page("modules")
    T.config.select_module("anatprep")
    settle()
    file = T.out / "exported" / "anatprep.json"
    file.parent.mkdir(exist_ok=True)
    check(T.config.export_selected_module(str(file)), T.config.error_text)
    with Answers(QMessageBox.StandardButton.Yes):
        press(T.config.save_module_template_button)
        settle()
        wait(0.3)
    names = [record.module.name for record in T.config.templates.modules().records]
    check("anatprep" in names, f"templates: {names}")
    second()
    page("modules")
    with Answers(QMessageBox.StandardButton.Yes):
        check(T.config.import_module(str(file)), T.config.error_text)
        settle()
    T.config.select_module("anatprep")
    settle()
    check("anatprep" in {m.name for m in T.config.configuration.modules()}, "not imported")
    return {"file": "exported/anatprep.json", "picture": picture(T.main, "F16_imported_module", MAIN_SIZE)}


# --- 2.3 QC execution and saving of ratings ---------------------------------------------------


def moving() -> dict:
    """Next, previous, double click; the question about unsaved changes; resuming."""

    second()
    controller, _seconds = start_qc("selection")
    space, flow = controller.workspace, controller.workflow
    items = [space.queue_table.model().identity_at(row) for row in range(4)]
    press(space.score_buttons["1"]["Good"])
    press(space.save_next_button)
    check(flow.current_easyqcid == items[1], "Save and next stays")
    press(space.previous_button)
    check(flow.current_easyqcid == items[0], "Previous stays")
    check(flow.current_module.scores["1"].value == "Good", "the saved rating is not shown")
    index = space.queue_table.model().index(2, 1)
    space.queue_table.doubleClicked.emit(index)
    wait(0.3)
    check(flow.current_easyqcid == items[2], "a double click does not open the item")
    press(space.score_buttons["1"]["Poor"])
    with Answers(QMessageBox.StandardButton.Cancel, shot="F17_unsaved") as answers:
        controller.close()
        wait(0.4)
    check(answers.texts and controller.isVisible(), "no question about the unsaved rating")
    with Answers(QMessageBox.StandardButton.Save):
        controller.close()
        wait_until(lambda: not controller.isVisible(), "the window stays open")
    settle()
    check(rating_file("selection", "rater1", items[2]).exists(), "the rating was not saved")
    controller, _seconds = start_qc("selection")
    current = controller.workflow.current_easyqcid
    close_qc(controller)
    check(current == items[2], f"resumed at {current}")
    return {"picture": "F17_unsaved.png"}


def two_raters() -> dict:
    """A second rater starts without scores and has files of their own."""

    second()
    controller, _seconds = start_qc("selection", rater="rater2")
    space = controller.workspace
    check(controller.workflow.current_module.scores["1"].value in (None, ""),
          "the second rater sees the first one's rating")
    check(space.save_next_action.shortcut().toString() == "Ctrl+Return", "wrong shortcut")
    space._open_identity("001_anat01")
    for _ in range(3):
        press(space.score_buttons["1"]["Fair"])
        space.save_next_action.trigger()
        wait(0.2)
    close_qc(controller)
    check(rating_file("selection", "rater2", "001_anat01").exists(), "no file of the second rater")
    check(json.loads(rating_file("selection", "rater1", "001_anat01").read_text("utf-8"))["scores"]["1"]["value"]
          == "Good", "the first rater's rating changed")
    return {}


def one_record() -> dict:
    """What the JSON file of one rating holds."""

    example()
    data = json.loads(rating_file("anatprep", "rater1", "003_anat01").read_text("utf-8"))
    check([data["scores"][key]["value"] for key in "123"] == ["1", "2", "2"], "wrong scores")
    check(data["notes"] == "Ringing in the frontal lobe", "wrong note")
    check(data["qc_filter"]["groups"] and len(data["commands"]) >= 2, "no snapshot of the module")
    check("sub-003_T1w.nii.gz" in json.dumps(data["code_exe"]), "not the command that ran")
    visit = data["history"][0]
    check(visit["enter"] <= visit["leave"], "no time of opening and closing")
    check(any(change["label"] == "headmotion" and change["to"] == "1"
              for change in visit["saves"][0]["changes"]), "the change is not in the history")
    controller, _seconds = start_qc("anatprep")
    controller.workspace.show_rating_history("003_anat01")
    wait(0.4)
    made = picture(the_window("History"), "F19_rating_history")
    close_qc(controller)
    second()
    controller, _seconds = start_qc("modes", viewer=True)
    content("mode_shell.txt")
    press(controller.workspace.score_buttons["1"]["3"])
    press(controller.workspace.save_button)
    wait_until(lambda: rating_file("modes", "rater1", "001_anat01").exists(), "not saved")
    close_qc(controller)
    check('"Test program"' in rating_file("modes", "rater1", "001_anat01").read_text("utf-8"),
          "the registered software version is not in the record")
    return {"picture": made, "keys": sorted(data)}


# --- 2.4 Results processing ---------------------------------------------------------------------


def results_tables() -> dict:
    """Wide with unrated items, long with one record per row; updated while rating."""

    second()
    page("results")
    T.main.refresh_results()
    settle()
    wide = picture(T.main, "F20_wide", MAIN_SIZE)
    check(T.table.count_label.text().startswith("12 "), f"{T.table.count_label.text()} instead of 12")
    press(T.main.results_page.mode_button)
    settle()
    wait(0.5)
    long = picture(T.main, "F20_long")
    rows = T.table.count_label.text()
    press(T.main.results_page.mode_button)
    settle()
    controller, _seconds = start_qc("selection", rater="rater3")
    press(controller.workspace.score_buttons["1"]["Good"])
    press(controller.workspace.save_button)
    wait_until(lambda: "selection.rater3.score1" in result_columns(), "the table does not follow the rating", 15)
    close_qc(controller)
    return {"pictures": [wide, long], "rows_in_long_format": rows}


def compare_raters() -> dict:
    """A formula compares two raters; the table is filtered and sorted by it."""

    second()
    page("results")
    made = formula_column(
        T.table.open_derived_column_dialog, "disagree",
        'IF(ISBLANK([selection.rater1.score1]) OR ISBLANK([selection.rater2.score1]), "", '
        'IF([selection.rater1.score1] = [selection.rater2.score1], "no", "yes"))',
        "F21_compare_raters", results=True)
    check("disagree" in result_columns(), "no column")
    filter_table(T.table, condition("disagree", "==", "yes"))
    T.table.apply_sort_rules((SortRule("easyqcid", False),))
    wait(0.3)
    second_picture = picture(T.main, "F21_filtered")
    count = T.table.count_label.text()
    filter_table(T.table, condition(None))
    T.table.apply_sort_rules(())
    check(count.startswith("2 "), f"{count}: 2 items should differ")
    return {"pictures": [made, second_picture]}


def carried_over() -> dict:
    """Ratings carried over by the association, used as criterion and in a command."""

    example()
    file = in_out("carried_over.txt")
    simple_module("final_check", {"decision": "exclude,keep"},
                  [("shell", f'echo ${{easyqcid}} ${{headmotion}} > "{file}"', "", "")])
    Path(file).unlink(missing_ok=True)
    made = filter_module("final_check", condition("headmotion", "==", "1"), "F22_criterion")
    controller, _seconds = start_qc("final_check", viewer=True)
    model = controller.workspace.queue_table.model()
    items = [model.identity_at(row) for row in range(model.rowCount())]
    text = content("carried_over.txt")
    close_qc(controller)
    T.config.select_module("final_check")
    check(items == ["003_rest01"], f"queue {items}")
    check(text.split() == ["003_rest01", "1"], f"the command wrote {text!r}")
    return {"picture": made}


def again() -> dict:
    """From the results table: open an item again, with the module as it was when rated."""

    second()
    page("modules")
    T.config.select_module("selection")
    settle()
    T.config.score_table.setItem(0, 1, QTableWidgetItem("bad,good"))
    press(T.config.save_module_button)
    settle()
    context = T.main.context_service.qc_row_context(T.main.current_context, "001_anat01")
    record = next(r for r in context.records if r.module_name == "selection" and r.rater == "rater1")
    known = list(T.main.qc_controllers)
    before = rating_file("selection", "rater1", "001_anat01").read_bytes()
    T.main._open_qc_row_record(record, T.main.current_context.context_revision)
    wait_until(lambda: any(c not in known for c in T.main.qc_controllers), "the record does not open")
    controller = next(c for c in T.main.qc_controllers if c not in known)
    wait(0.5)
    made = picture(controller, "F23_record_as_rated")
    options = list(controller.workspace.score_buttons["1"])
    close_qc(controller)
    check({"Poor", "Fair", "Good"} <= {str(o) for o in options}, f"options {options}, not those of the rating")
    check(rating_file("selection", "rater1", "001_anat01").read_bytes() == before, "looking changed the record")
    page("modules")
    T.config.score_table.setItem(0, 1, QTableWidgetItem("Poor,Fair,Good"))
    press(T.config.save_module_button)
    settle()
    # The inspection materials of one row: the commands of a module run for this item.
    file = WORK / "mode_shell.txt"
    file.unlink(missing_ok=True)
    context = T.main.context_service.qc_row_context(T.main.current_context, "002_rest01")
    entry = next(m for m in context.modules if m.module_name == "modes")
    known = list(T.main.qc_controllers)
    T.main._open_execute_qc_row_module("002_rest01", entry, T.main.current_context.context_revision)
    opened = lambda: [c for c in T.main.qc_controllers if c not in known and c.isVisible()]  # noqa: E731
    wait_until(opened, "no QC window for the row")
    text = content("mode_shell.txt")
    for controller in opened():
        close_qc(controller)
    check(text.startswith("002_rest01"), f"the command ran for {text!r}")
    return {"picture": made}


# --- 2 Work journal, documentation, languages ---------------------------------------------------------


def journal() -> dict:
    """List import, new field, module change and export are recorded; a comment is added."""

    example()
    window = T.main.open_journal()
    window.resize(DIALOG_SIZE)
    window.reload()
    wait(0.4)
    kinds = {entry.tag for entry in window.entries if entry.auto}
    for kind in ("table.", "column.", "module.", "export"):
        check(any(kind in one for one in kinds), f"nothing about {kind} in the journal: {sorted(kinds)}")
    entry = next(e for e in window.entries if e.auto)
    window.select_entry(entry.id)
    original = QInputDialog.getMultiLineText
    QInputDialog.getMultiLineText = staticmethod(lambda *_a, **_k: ("Checked by the test", True))
    try:
        check(window.add_comment(), "the comment was not taken")
    finally:
        QInputDialog.getMultiLineText = original
    check(any(c.text == "Checked by the test" for e in window.entries for c in e.comments), "no comment")
    made = picture(window, "F24_work_journal")
    file = window.export_entries(T.out / "exported" / "work_journal.md")
    window.close()
    return {"picture": made, "kinds": sorted(kinds), "file": f"exported/{Path(file).name}"}


def documentation() -> dict:
    started = time.monotonic()
    manual = T.main.open_manual()
    wait_until(lambda: manual.tree.topLevelItemCount() > 3, "the documentation is empty")
    seconds = time.monotonic() - started
    manual.resize(DIALOG_SIZE)
    manual.search_edit.setText("Freeview")
    wait(0.6)
    made = picture(manual, "F25_documentation")
    manual.search_edit.clear()
    manual.close()
    return {"picture": made, "times": {"open": round(seconds, 2)}}


def languages() -> dict:
    example()
    made, before = [], T.main.language.language
    for code in ("zh_CN", "en"):
        set_language(code)
        for name in PAGES:
            page(name)
            made.append(picture(T.main, f"F26_{code}_{name}", MAIN_SIZE))
        text = T.main.navigation.item(PAGES["results"]).text()
        check(("质控" in text) == (code == "zh_CN"), f"the navigation says {text!r}")
    set_language(before)
    return {"pictures": made}


# --- What went wrong in earlier tests -------------------------------------------------------------------


def close_buttons() -> dict:
    """The windows of the import page can be closed (gray buttons on Windows)."""

    second()
    importer = T.importer
    page("import")
    press(importer.file_mode_button)
    importer.source_path_edit.setText(str(FILES / "qc_list.csv"))
    press(importer.read_preview_button)
    wait_until(lambda: len(importer.draft) == 10, "the CSV file is not read")
    settle()
    importer.preview_window.close()  # opened by reading the file
    wait(0.1)
    dead, stuck = [], []
    names = ("open_preview_window", "open_filter_dialog", "open_sort_dialog", "open_columns_dialog",
             "open_rename_column_dialog", "open_delete_rows_dialog", "open_delete_columns_dialog",
             "open_derived_column_dialog")
    for name in names:
        before = shown()
        getattr(importer, name)()
        wait(0.3)
        window = next((top for top in shown() if top not in before), None)
        check(window is not None, f"{name} opened nothing")
        if not can_be_closed(window):
            dead.append(name)
        window.close()
        wait(0.2)
        if any(top not in before for top in shown()):
            stuck.append(name)
    clear_draft()
    check(not dead and not stuck, f"gray close button: {dead}; does not close: {stuck}")
    return {"windows": len(names)}


def can_be_closed(window) -> bool:
    if not WINDOWS:
        return bool(window.windowFlags() & Qt.WindowType.WindowCloseButtonHint)
    import ctypes

    user32 = ctypes.windll.user32
    user32.GetSystemMenu.restype = ctypes.c_void_p
    user32.GetSystemMenu.argtypes = [ctypes.c_void_p, ctypes.c_bool]
    user32.GetMenuState.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_uint]
    return not user32.GetMenuState(user32.GetSystemMenu(int(window.winId()), False), 0xF060, 0) & 3


def lost_columns() -> dict:
    """Replacing the list by one without a column that a module needs asks first."""

    example()
    importer = T.importer
    page("import")
    press(importer.file_mode_button)
    importer.source_path_edit.setText(str(FILES / "short_list.csv"))
    press(importer.read_preview_button)
    wait_until(lambda: len(importer.draft) == 10, "the CSV file is not read")
    select(importer.write_mode_combo, "replace")
    settle()
    with Answers(QMessageBox.StandardButton.No, shot="F28_lost_columns") as answers:
        press(importer.apply_button)
        wait(0.6)
    clear_draft()
    check(answers.texts and "moddir" in answers.texts[0], f"the question says {answers.texts}")
    check("moddir" in master_list(), "the list was replaced in spite of No")
    return {"picture": "F28_lost_columns.png"}


def progress() -> dict:
    """The project page shows how far each module is."""

    example()
    page("project")
    wait(0.3)
    done = {one.name: (one.rated, one.total) for one in T.main.project_overview._progress} if hasattr(
        T.main, "project_overview") else {}
    return {"picture": picture(T.main, "F29_progress", MAIN_SIZE), "progress": str(done)}


STEPS = [
    ("F01", "Import a project", import_project, "2.1"),
    ("F02", "Clone a project", clone_project, "2.1"),
    ("F03", "A project in a folder with a space and Chinese characters", second_project, "2.1"),
    ("F04", "Items from CSV; fields from Excel, joined by a field", from_file, "2.1; Discussion"),
    ("F05", "Items from a folder", from_folder, "2.1"),
    ("F06", "Items typed in and added to the list", typed_in, "2.1"),
    ("F07", "Items from shell code with a constant; code template", shell_code, "2.1"),
    ("F08", "Import draft: Python field, delete field, filter", tidy_draft, "2.1"),
    ("F09", "Master list: Python field; code template", python_template, "2.1"),
    ("F10", "Selection criteria: none, a marking field, updated queue", criteria, "2.2"),
    ("F11", "Three modes; terminal variables; several commands at once", modes, "2.2; S5"),
    ("F12", "Debug window: expanded command, output, error", debug_window, "2.2"),
    ("F13", "Register software version and operating system", versions, "2.2"),
    ("F14", "A program that does not start", not_started, "2.3"),
    ("F15", "Close the previous program, or leave it open", leave_open, "2.2"),
    ("F16", "Export and import a module; module template", reuse_module, "2.2"),
    ("F17", "Previous, double click, unsaved changes, resuming", moving, "2.3"),
    ("F18", "A second rater, with keyboard shortcuts", two_raters, "2.3"),
    ("F19", "Content of a rating record; rating history", one_record, "2.3"),
    ("F20", "Results: wide, long, updated while rating", results_tables, "2.4"),
    ("F21", "Results: compare raters, filter, sort", compare_raters, "2.4"),
    ("F22", "Carried-over ratings as criterion and in a command", carried_over, "2.4"),
    ("F23", "Re-inspection with the module as it was when rated", again, "2.4"),
    ("F24", "Work journal: automatic entries, comment, export", journal, "2"),
    ("F25", "Built-in documentation", documentation, "2"),
    ("F26", "All pages in Chinese and English", languages, "-"),
    ("F27", "Windows of the import page can be closed", close_buttons, "-"),
    ("F28", "Question before a needed column gets lost", lost_columns, "-"),
    ("F29", "Rating progress on the project page", progress, "2.1 (Figure 2A)"),
]
