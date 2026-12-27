"""Compatibility with external programs: every example module of the documentation.

For every module: open, next item, close; times, windows, programs that stay
behind, and pictures of one size. The commands: see module_files.py.
"""

import json
from pathlib import Path

from PySide6.QtWidgets import QMessageBox

from module_files import CONSTANT_OF, MODULES, constants, module_file
from tools import (
    Answers, T, Viewing, add_constants, check, children, consoles, left_running,
    make_project, page, preview_code, press, settle, start_qc, wait, wait_until,
    write_draft, formula_column,
)

WORK = Path(T.settings["work"])
WINDOWS = T.settings["system"] == "windows"


def wanted() -> list[dict]:
    """The modules whose program is there and that this run asks for."""

    only = T.settings.get("only") or []
    known = T.settings["programs"]
    chosen = [spec for spec in MODULES if not only or f"V_{spec['name']}" in only]
    return [spec for spec in chosen if known.get(spec["program"])]


def set_up() -> dict:
    make_project("viewers", WORK)
    values = constants(T.settings["data"], T.settings["examples"])
    for name, path in T.settings["programs"].items():
        values[CONSTANT_OF.get(name, name)] = path
    add_constants(values)
    preview_code("ReadFromBIDS")
    formula_column(T.importer.open_derived_column_dialog, "moddir", 'IF([mod] = "func", [task], "anat")')
    T.importer.preview_window.close()
    write_draft("replace")
    folder = T.out / "modules"
    folder.mkdir(exist_ok=True)
    page("modules")
    for spec in wanted():
        file = folder / f"{spec['name']}.json"
        file.write_text(json.dumps(module_file(spec, T.system), ensure_ascii=False, indent=1), encoding="utf-8")
        with Answers(QMessageBox.StandardButton.Yes):
            check(T.config.import_module(str(file)), f"{file.name}: {T.config.error_text}")
            settle()
    return {"modules": len(wanted())}


def view(spec: dict):
    """Open an item, go to the next one, close: times and pictures of each."""

    def run() -> dict:
        viewing = Viewing(spec["name"], f"V_{spec['name']}", spec.get("wait_for", ""),
                          spec.get("quiet", 3.0))
        viewing.open(viewing.space.open_current_viewer)
        for _ in range(int(T.settings.get("items", 2)) - 1):
            viewing.open(lambda: press(viewing.space.next_button))
        in_wsl = spec["program"] if WINDOWS and spec["program"] in ("freeview", "fsleyes") else ""
        done = viewing.close(handed_over=spec.get("handed_over", False), in_wsl=in_wsl)
        done.update(title=spec["label"], program=spec["program"], should_show=spec["should_show"],
                    same_picture_as=spec.get("same_picture_as", ""), mode=spec["mode"])
        T.results["viewers"][spec["name"]] = done
        # A picture viewer or browser that is open already may show the next item in the same window.
        needed = done["runs"][:1] if spec.get("handed_over") else done["runs"]
        check(all(run["window"] is not None for run in needed),
              "no window appeared: " + " | ".join(done["messages"]))
        check(not done["left_running"], f"still running after closing: {done['left_running']}")
        check(not any(run.get("console_windows") for run in done["runs"]), "a console window opened")
        return {"pictures": [p for run in done["runs"] for p in run["pictures"]]}

    return run


def many_times(spec: dict):
    """Next, eight times in quick succession: only the last item's program may stay."""

    def run() -> dict:
        controller, _seconds = start_qc(spec["name"], viewer=True)
        wait(1.0)
        before = consoles()
        space = controller.workspace
        forward = True
        for _ in range(8):
            if not (space.next_button if forward else space.previous_button).isEnabled():
                forward = not forward  # the end of the list
            press(space.next_button if forward else space.previous_button)
            wait(0.5)
        wait_until(lambda: children(), "no program runs", 60)
        wait(5)
        running = children()
        count = len([name for name in running.values() if name not in ("wslhost.exe",)])
        opened = consoles() - before
        controller.close()
        wait(0.5)
        rest = left_running(running)
        settle()
        check(count >= 1, "the last item has no viewer")
        check(not rest, f"still running after closing: {rest}")
        check(opened <= 0, f"{opened} console windows opened")
        return {"programs_at_the_end": sorted(running.values())}

    return run


def quit_with_viewer(spec: dict):
    """Quit EasyQC while a viewer is open: nothing may stay. The last step of all."""

    def run() -> dict:
        start_qc(spec["name"], viewer=True)
        wait_until(lambda: children(), "no program runs", 60)
        wait(3)
        running = children()
        with Answers(QMessageBox.StandardButton.Yes, QMessageBox.StandardButton.Yes):
            T.main.close()
            wait(1.0)
        check(not T.main.isVisible(), "EasyQC did not close")
        rest = left_running(running)
        check(not rest, f"still running after EasyQC was closed: {rest}")
        return {"programs": sorted(running.values())}

    return run


def steps():
    chosen = wanted()
    if not chosen:
        return
    set_up()
    for spec in chosen:
        yield f"V_{spec['name']}", spec["label"], view(spec)
    if T.settings.get("only"):
        return
    firsts = {}
    for spec in chosen:
        if not spec.get("handed_over") and spec["program"] not in ("python", "rscript", "matlab"):
            firsts.setdefault(spec["program"], spec)
    for program, spec in firsts.items():
        yield f"N_{program}", f"{program}: next item eight times quickly", many_times(spec)
    if firsts:
        spec = firsts.get("mricrogl") or next(iter(firsts.values()))
        yield "Q_quit", "Quit EasyQC while a viewer is open", quit_with_viewer(spec)
