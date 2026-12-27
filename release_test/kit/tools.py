"""What the parts of the test share: waiting, checking, pictures, viewers' windows.

Runs inside EasyQC (EasyQC --script ...). Works on Linux, macOS and Windows.
"""

import ctypes
import json
import os
import re
import subprocess
import time
import traceback
from pathlib import Path

import numpy as np
from PySide6.QtCore import QPoint, QRect, QSize, Qt, QTimer
from PySide6.QtGui import QGuiApplication, QImage, QPainter
from PySide6.QtWidgets import QApplication, QDialog, QMessageBox, QWidget

# The same window sizes on every system, so that all pictures have the same size.
MAIN_SIZE = QSize(1280, 760)
QC_SIZE = QSize(600, 740)
DIALOG_SIZE = QSize(1040, 740)
VIEWER_AREA = QRect(0, 0, 1140, 800)  # the part of the screen that viewers get
VIEWER_WINDOW = QRect(0, 30, 1100, 720)

HERE = Path(__file__).resolve().parent


class Test:
    """The settings of this run, EasyQC's window, and what was found."""

    settings: dict = {}
    main = None
    results: dict = {"steps": [], "viewers": {}, "case": {}}


T = Test


def begin(window, settings_file: str) -> None:
    T.settings = json.loads(Path(settings_file).read_text(encoding="utf-8"))
    T.main = window
    T.out = Path(T.settings["out"])
    T.pictures = T.out / "pictures"
    T.pictures.mkdir(parents=True, exist_ok=True)
    T.system = T.settings["system"]  # linux, mac or windows
    T.config = window.config_workspace
    T.importer = window.config_workspace.subjects_tab
    T.master = window.table_workspace
    T.table = window.results_workspace
    T.watchman = Watchman()


def save_results() -> None:
    file = T.out / "inside.json"
    file.write_text(json.dumps(T.results, ensure_ascii=False, indent=1), encoding="utf-8")


# --- waiting and checking ---------------------------------------------------------


def wait(seconds: float) -> None:
    end = time.monotonic() + seconds
    while True:
        QApplication.processEvents()
        if time.monotonic() >= end:
            return
        time.sleep(0.005)


def wait_until(condition, what: str, limit: float = 30.0) -> float:
    """Wait for ``condition``; return the seconds it took."""

    started = time.monotonic()
    while not condition():
        if time.monotonic() - started > limit:
            raise AssertionError(f"not within {limit:.0f} s: {what}")
        QApplication.processEvents()
        time.sleep(0.003)
    return time.monotonic() - started


def check(value, what: str) -> None:
    if not value:
        raise AssertionError(what)


def busy() -> bool:
    main, config = T.main, T.config
    return bool(
        main.context_task_controller.busy
        or main._pending_context is not None
        or T.importer.task_controller.busy
        or getattr(T.importer, "_match_stale", False)
        or config.module_filter_write_busy
        or config.module_filter_task_controller.busy
        or config.io_task_controller.busy
    )


def settle(limit: float = 60.0) -> None:
    """Wait until EasyQC has finished what it was asked to do."""

    quiet = time.monotonic()
    end = quiet + limit
    while time.monotonic() - quiet < 0.08:
        QApplication.processEvents()
        if busy():
            quiet = time.monotonic()
        check(time.monotonic() < end, f"EasyQC is still working after {limit:.0f} s")
        time.sleep(0.003)


def press(button) -> None:
    wait_until(button.isEnabled, f"button {button.text()!r} can be pressed", 5)
    button.click()
    QApplication.processEvents()


def select(combo, value) -> None:
    index = combo.findData(value)
    if index < 0:
        index = combo.findText(str(value))
    check(index >= 0, f"no choice {value!r}")
    combo.setCurrentIndex(index)
    QApplication.processEvents()


def shown(of_class: str = "") -> list[QWidget]:
    """The visible windows, newest class name match first."""

    tops = [top for top in QApplication.topLevelWidgets() if top.isVisible()]
    return [top for top in tops if of_class in type(top).__name__] if of_class else tops


def the_window(of_class: str) -> QWidget:
    """The one visible window of this kind."""

    found = shown(of_class)
    check(len(found) == 1, f"{len(found)} windows {of_class} instead of one")
    return found[0]


def picture(widget: QWidget, name: str, size: QSize | None = None) -> str:
    """A picture of one window, one pixel per point on every screen."""

    top = widget.window()
    if size is not None:
        top.resize(size)
    wait(0.35)
    return keep(top.grab().toImage(), name, top.size())


def keep(image: QImage, name: str, points: QSize | None = None) -> str:
    image.setDevicePixelRatio(1.0)
    if points is not None and image.size() != points and not image.isNull():
        image = image.scaled(
            points, Qt.AspectRatioMode.IgnoreAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )
    check(image.save(str(T.pictures / f"{name}.png")), f"could not write {name}.png")
    return f"{name}.png"


class Watchman:
    """A question that no step expects is written down and cancelled, so nothing hangs."""

    def __init__(self) -> None:
        self.waiting, self.since = None, 0.0
        self.timer = QTimer()
        self.timer.setInterval(500)
        self.timer.timeout.connect(self._look)
        self.timer.start()

    def _look(self) -> None:
        box = QApplication.activeModalWidget()
        if box is None or box is not self.waiting:
            self.waiting, self.since = box, time.monotonic()
            return
        if time.monotonic() - self.since < 8:
            return
        text = box.text() if isinstance(box, QMessageBox) else box.windowTitle()
        T.results.setdefault("unexpected_questions", []).append(text)
        self.waiting = None
        box.reject() if isinstance(box, QDialog) else box.close()


class Answers:
    """Answers the questions EasyQC asks meanwhile, and keeps their text."""

    def __init__(self, *buttons, shot: str = "") -> None:
        self.buttons, self.shot = list(buttons), shot
        self.texts: list[str] = []
        self.timer = QTimer()
        self.timer.setInterval(60)
        self.timer.timeout.connect(self._look)

    def __enter__(self):
        self.timer.start()
        return self

    def __exit__(self, *_exc) -> None:
        self.timer.stop()

    def _look(self) -> None:
        box = QApplication.activeModalWidget()
        if not isinstance(box, QMessageBox) or not self.buttons:
            return
        self.texts.append(box.text())
        if self.shot:
            keep(box.grab().toImage(), self.shot, box.size())
            self.shot = ""
        button = box.button(self.buttons.pop(0)) or box.defaultButton()
        if button is not None:
            button.click()


def step(number: str, title: str, action, paper: str = "") -> bool:
    """Run one step; a failure is recorded and the next step goes on."""

    only = T.settings.get("only") or []
    if only and number not in only:
        return False
    entry = {"id": number, "title": title, "paper": paper, "result": "pass"}
    T.results["steps"].append(entry)
    started = time.monotonic()
    try:
        entry.update(action() or {})
        settle()
    except Exception as error:
        entry["result"] = "fail"
        entry["error"] = f"{type(error).__name__}: {error}"
        entry["trace"] = traceback.format_exc()[-1800:]
        tidy(number, entry)
    entry["seconds_in_all"] = round(time.monotonic() - started, 2)
    save_results()
    return entry["result"] == "pass"


def tidy(number: str, entry: dict) -> None:
    """After a failure: a picture of every window, then close all but the main one."""

    made = []
    for count, top in enumerate(shown()):
        try:
            made.append(picture(top, f"{number}_failure_{count + 1}"))
        except Exception as error:
            made.append(str(error))
    entry["pictures_of_failure"] = made
    with Answers(*[QMessageBox.StandardButton.Discard] * 5):
        for top in shown():
            if top is not T.main:
                top.close()
        wait(0.3)


# --- the pages of EasyQC -------------------------------------------------------------

PAGES = {"project": 0, "constants": 1, "import": 2, "list": 3, "modules": 4, "results": 5}


def page(name: str) -> None:
    T.main.navigation.setCurrentRow(PAGES[name])
    wait(0.15)


def master_list():
    return T.config.configuration.subjects()


def result_columns() -> set[str]:
    """The columns of the results table as it is shown."""

    return {profile.name for profile in T.table.service.profiles}


def condition(column: str | None, operator: str = "==", value=""):
    """A filter with one condition, as the filter window makes it."""

    from models.table_view_state import FilterCondition, FilterExpression, FilterGroup

    if column is None:
        return FilterExpression()
    return FilterExpression("all", (FilterGroup(
        "group-1", "all", (FilterCondition(column, operator, value, "filter-1"),)
    ),))


def filter_table(table, expression, shot: str = "") -> str:
    table.open_filter_dialog()
    wait(0.2)
    return fill_filter(expression, shot)


def fill_filter(expression, shot: str = "") -> str:
    """Fill the open filter window and press Apply."""

    dialog = the_window("FilterDialog")
    dialog.editor.set_expression(expression)
    wait(0.1)
    made = picture(dialog, shot) if shot else ""
    press(dialog.apply_button)
    settle()
    wait(0.1)
    check(not shown("FilterDialog"), f"the filter was not accepted: {T.config.error_text}")
    return made


def filter_module(name: str, expression, shot: str = "") -> str:
    """Set the selection criteria of a module in its filter window."""

    page("modules")
    T.config.select_module(name)
    settle()
    press(T.config.set_module_filter_button)
    wait(0.3)
    return fill_filter(expression, shot)


def make_project(name: str, folder: Path) -> None:
    page("project")
    check(T.config.create_project(name, str(folder)), T.config.error_text)
    settle()
    check(T.main.load_project(name), f"project {name} does not open")
    settle()


def add_constants(values: dict[str, str]) -> None:
    page("constants")
    for name, value in values.items():
        T.config.constant_name.setText(name)
        T.config.constant_value.setText(value)
        press(T.config.save_constant_button)
        check(not T.config.constant_error_label.text(), T.config.constant_error_label.text())
    settle()
    stored = T.config.configuration.constants()
    check(all(stored.get(n) == v for n, v in values.items()), "a constant was not stored")


def preview_code(name: str) -> None:
    """Import page: load a built-in code template and run it."""

    importer = T.importer
    page("import")
    press(importer.code_mode_button)
    editor = importer.code_editor
    script = editor.store.find("builtin", name)
    check(script is not None, f"no built-in template {name}")
    editor.load_template(script, "builtin")
    importer.read_preview()
    wait_until(lambda: not busy() and not importer.draft.empty, "the code gives no table", 60)


def write_draft(mode: str = "") -> None:
    """Import page: write the draft into the master list."""

    if mode:
        select(T.importer.write_mode_combo, mode)
    settle()
    with Answers(QMessageBox.StandardButton.Yes, QMessageBox.StandardButton.Yes):
        press(T.importer.apply_button)
        settle(180)
    check(not T.importer.error_text, T.importer.error_text)


def formula_column(opener, name: str, formula: str, shot: str = "", results: bool = False) -> str:
    """A new column with a formula, in the window that ``opener`` opens."""

    dialog = opener() or the_window("DerivedColumnDialog")
    wait(0.2)
    dialog.resize(DIALOG_SIZE)
    dialog.mode_tabs.setCurrentWidget(dialog.advanced_page)
    dialog.name_edit.setText(name)
    dialog.editor.formula_edit.setPlainText(formula)
    wait(0.2)
    press(dialog.preview_button)
    wait_until(lambda: dialog.preview_table.model() is not None
               and dialog.preview_table.model().rowCount() > 0, "no preview of the formula")
    if results:
        press(dialog.results_button)  # keep the column in the results table only
    made = picture(dialog, shot) if shot else ""
    press(dialog.generate_button)
    settle()
    wait(0.2)
    return made


def python_column(opener, code: str, shot: str = "", results: bool = False) -> str:
    """New columns with Python code, in the window that ``opener`` opens."""

    dialog = opener() or the_window("DerivedColumnDialog")
    wait(0.2)
    dialog.resize(DIALOG_SIZE)
    dialog.mode_tabs.setCurrentWidget(dialog.python_page)
    dialog.python_page.set_code(code)
    wait(0.1)
    check(dialog.python_page.run(), "the code did not start")
    wait_until(lambda: not dialog.python_page.busy and dialog.python_page.applicable,
               "the code gives no result", 60)
    if results:
        press(dialog.results_button)
    made = picture(dialog, shot) if shot else ""
    press(dialog.generate_button)
    settle()
    wait(0.2)
    return made


def start_qc(module: str, *, viewer: bool = False, rater: str | None = None):
    """Start QC of a module: the QC window and the seconds until it was there."""

    known = list(T.main.qc_controllers)
    started = time.monotonic()
    check(T.main.start_qc_module(module, launch_viewer=viewer, rater_override=rater),
          f"QC of {module} does not start: {T.main.shell_error_label.text()}")
    wait_until(lambda: any(c not in known and c.isVisible() for c in T.main.qc_controllers),
               "no QC window")
    seconds = time.monotonic() - started
    controller = next(c for c in T.main.qc_controllers if c not in known)
    area = QGuiApplication.primaryScreen().availableGeometry()
    controller.resize(QC_SIZE)
    controller.move(QPoint(max(area.right() - QC_SIZE.width(), VIEWER_AREA.right() + 5), area.top()))
    return controller, seconds


def close_qc(controller) -> None:
    # Just after it opens, the window refuses to close and says "please wait".
    wait_until(lambda: not controller.workspace.filter_busy, "the QC window is still busy")
    controller.close()
    wait_until(lambda: not controller.isVisible(), "the QC window does not close")
    settle()


def rating_file(module: str, rater: str, easyqcid: str) -> Path:
    root = Path(T.config.configuration.current_project.path)
    return root / "RatingFiles" / module / rater / f"{module}-{rater}-{easyqcid}.json"


def set_language(code: str) -> None:
    T.main.language.set_language(code)
    wait(0.3)


# --- the screen -------------------------------------------------------------------------


def screen_picture() -> QImage:
    """The main screen, one pixel per point."""

    screen = QGuiApplication.primaryScreen()
    if T.system == "mac":
        target = T.out / "screen.tmp.png"
        subprocess.run(["/usr/sbin/screencapture", "-x", "-m", str(target)], check=True, timeout=20)
        image = QImage(str(target))
        target.unlink(missing_ok=True)
    else:
        image = screen.grabWindow(0).toImage()
    image.setDevicePixelRatio(1.0)
    points = screen.geometry().size()
    if image.size() != points and not image.isNull():
        image = image.scaled(points, Qt.AspectRatioMode.IgnoreAspectRatio,
                             Qt.TransformationMode.SmoothTransformation)
    return image


def look() -> np.ndarray:
    """The viewers' part of the screen, small and gray, without EasyQC's windows."""

    part = screen_picture().copy(VIEWER_AREA)
    painter = QPainter(part)
    for top in shown():
        frame = top.frameGeometry()
        if frame.intersects(VIEWER_AREA) and not top.isMinimized():
            painter.fillRect(frame.intersected(VIEWER_AREA), Qt.GlobalColor.black)
    painter.end()
    small = part.scaled(310, 220).convertToFormat(QImage.Format.Format_Grayscale8)
    data = np.frombuffer(small.constBits(), np.uint8)
    return data.reshape(small.height(), small.bytesPerLine())[:, :310].astype(np.int16)


def changed(a: np.ndarray, b: np.ndarray) -> float:
    return float((np.abs(a - b) > 12).mean())


def watch(base: np.ndarray, before: np.ndarray, started: float, limit: float,
          finished=lambda: True, fetch=lambda: None, quiet: float = 3.0) -> dict:
    """When a viewer's window appears, and when the picture has stopped changing.

    ``base`` is the screen without a viewer, ``before`` the screen when the
    viewer was asked for: the window of the item before may still be there.
    ``finished`` says whether the viewer has read everything; ``fetch`` brings a
    window that opened outside the viewers' part of the screen into it. The picture
    is complete when nothing has changed for ``quiet`` seconds, which do not count.
    """

    previous, gone = before, changed(base, before) < 0.01
    appeared = over = last_change = None
    looks, next_fetch = 0, 3.0
    while True:
        QApplication.processEvents()
        now = time.monotonic() - started
        current = look()
        looks += 1
        if changed(base, current) <= 0.01:
            gone, appeared = True, None  # nothing there (or only a start picture before)
        elif gone and appeared is None:
            appeared = now
        elif not gone and over is None and changed(before, current) > 0.01:
            over = now  # drawn over the window of the item before
        if changed(previous, current) > 0.002:
            last_change = now
        previous = current
        seen = appeared if gone else over
        if not finished():
            last_change = now
        if seen is not None and now - (last_change or now) > quiet:
            break
        if seen is None and now > next_fetch:
            fetch()
            next_fetch = time.monotonic() - started + 2.0
        if now > limit:
            break
        time.sleep(0.04)
    return {
        "window": None if seen is None else round(seen, 2),
        "ready": None if seen is None else round(max(seen, last_change or 0), 2),
        "looked_every": round(now / looks, 2),
    }


def stand_still(limit: float = 25.0) -> None:
    """Wait until nothing on the viewers' part of the screen has changed for 1.2 s."""

    previous, since, end = look(), time.monotonic(), time.monotonic() + limit
    while time.monotonic() - since < 1.2 and time.monotonic() < end:
        wait(0.15)
        current = look()
        if changed(previous, current) > 0.002:
            since = time.monotonic()
        previous = current


# --- windows and programs of the system -----------------------------------------------------


def run_quiet(command: list[str], **more):
    if T.system == "windows":
        more["creationflags"] = 0x08000000
    return subprocess.run(command, capture_output=True, **more)


def windows_now() -> dict:
    """The windows of other programs: ``{handle: title}``. On macOS: programs."""

    mine = {int(top.winId()) for top in shown()}
    if T.system == "windows":
        return {handle: title for handle, title in _windows_windows().items() if handle not in mine}
    if T.system == "mac":
        script = ('tell application "System Events" to get {unix id, name} of '
                  "(processes whose visible is true and background only is false)")
        text = run_quiet(["/usr/bin/osascript", "-e", script]).stdout.decode("utf-8", "replace")
        parts = [part.strip() for part in text.split(",")]
        half = len(parts) // 2
        return {int(pid): name for pid, name in zip(parts[:half], parts[half:])
                if pid.isdigit() and int(pid) != os.getpid()}
    try:
        text = run_quiet(["wmctrl", "-l"]).stdout.decode("utf-8", "replace")
    except FileNotFoundError:
        return {}
    lines = [line.split(None, 3) for line in text.splitlines()]
    return {line[0]: (line[3] if len(line) > 3 else "")
            for line in lines if line and int(line[0], 16) not in mine}


def _windows_windows() -> dict:
    found, user32 = {}, ctypes.windll.user32
    kind = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)

    def one(handle, _more):
        box = (ctypes.c_long * 4)()
        user32.GetWindowRect(ctypes.c_void_p(handle), box)
        if user32.IsWindowVisible(ctypes.c_void_p(handle)) and box[2] - box[0] > 250:
            title = ctypes.create_unicode_buffer(300)
            user32.GetWindowTextW(ctypes.c_void_p(handle), title, 300)
            found[handle] = title.value
        return True

    user32.EnumWindows(kind(one), None)
    return found


def place(handle) -> bool:
    """Give a viewer's window the place and size that all viewers get, in front.

    Some programs first show an empty window and move the real one afterwards,
    so the place is looked up again until it stays. The size may differ: some
    programs have a smallest size.
    """

    for _ in range(8):
        _put(handle)
        wait(0.4)
        corner = _corner(handle)
        if corner is None:
            return False
        if all(abs(a - b) <= 45 for a, b in zip(corner, VIEWER_WINDOW.getRect())):
            return True
    return False


def _corner(handle) -> tuple[int, int] | None:
    """Left and top of a viewer's window in points; None when it cannot be found."""

    if T.system == "windows":
        box = (ctypes.c_long * 4)()
        if not ctypes.windll.user32.GetWindowRect(ctypes.c_void_p(handle), box):
            return None
        ratio = QGuiApplication.primaryScreen().devicePixelRatio()
        return round(box[0] / ratio), round(box[1] / ratio)
    if T.system == "mac":
        script = (f'tell application "System Events" to tell (first process whose unix id is {handle})\n'
                  f"{MAC_LARGEST}get position of best\nend tell")
        numbers = re.findall(r"-?\d+", run_quiet(["/usr/bin/osascript", "-e", script]).stdout.decode())
        return tuple(map(int, numbers[:2])) if len(numbers) >= 2 else None
    text = run_quiet(["wmctrl", "-l", "-G"]).stdout.decode("utf-8", "replace")
    found = next((line.split() for line in text.splitlines() if line.startswith(handle)), None)
    return (int(found[2]), int(found[3])) if found else None


# The largest window of a program: wb_view, for one, starts with an empty one of 0 x 0.
MAC_LARGEST = """set best to window 1
set most to 0
repeat with one in windows
set {w, h} to size of one
if w * h > most then
set most to w * h
set best to one
end if
end repeat
"""


def _put(handle) -> bool:
    x, y, w, h = VIEWER_WINDOW.getRect()
    if T.system == "windows":
        ratio = QGuiApplication.primaryScreen().devicePixelRatio()
        x, y, w, h = (round(value * ratio) for value in (x, y, w, h))
        user32 = ctypes.windll.user32
        user32.ShowWindow(ctypes.c_void_p(handle), 1)  # not maximized
        # On top for a moment: the way to bring another program's window forward.
        for order in (-1, -2):
            user32.SetWindowPos(ctypes.c_void_p(handle), ctypes.c_void_p(order), x, y, w, h, 0x0010)
        return True
    if T.system == "mac":
        script = (f'tell application "System Events" to tell (first process whose unix id is {handle})\n'
                  f"set frontmost to true\n{MAC_LARGEST}set position of best to {{{x}, {y}}}\n"
                  f"set size of best to {{{w}, {h}}}\nend tell")
        return run_quiet(["/usr/bin/osascript", "-e", script]).returncode == 0
    done = run_quiet(["wmctrl", "-i", "-r", handle, "-b", "remove,maximized_vert,maximized_horz"])
    run_quiet(["wmctrl", "-i", "-r", handle, "-e", f"0,{x},{y},{w},{h}"])
    run_quiet(["wmctrl", "-i", "-a", handle])
    return done.returncode == 0


def processes() -> dict[int, tuple[int, str]]:
    """All programs that run now: ``{pid: (parent, name)}``."""

    if T.system == "windows":
        text = run_quiet([
            "powershell", "-NoProfile", "-Command",
            "Get-CimInstance Win32_Process | ForEach-Object "
            '{ "$($_.ProcessId) $($_.ParentProcessId) $($_.Name)" }',
        ]).stdout
    else:
        text = run_quiet(["/bin/ps", "-axo", "pid=,ppid=,stat=,comm="]).stdout
    rows = {}
    for line in text.decode("utf-8", "replace").splitlines():
        part = line.split(None, 2 if T.system == "windows" else 3)
        if len(part) > 2 and part[0].isdigit() and not part[2].startswith("Z"):
            rows[int(part[0])] = (int(part[1]), re.split(r"[\\/]", part[-1].strip())[-1])
    return rows


HELPERS = {"ps", "powershell.exe", "conhost.exe", "wmctrl", "screencapture", "osascript",
           "sh", "bash", "dash", "zsh", "cmd.exe"}


def children() -> dict[int, str]:
    """The programs that EasyQC has started and that still run: ``{pid: name}``."""

    rows = processes()
    below, grown = {os.getpid()}, True
    while grown:
        more = {pid for pid, (parent, _name) in rows.items() if parent in below} - below
        below |= more
        grown = bool(more)
    return {p: rows[p][1] for p in below - {os.getpid()} if rows[p][1] not in HELPERS}


def left_running(seen: dict[int, str], in_wsl: str = "") -> list[str]:
    """Which of these programs still run although EasyQC should have ended them."""

    end = time.monotonic() + 8
    while True:
        rows = processes()
        still = [name for pid, name in seen.items() if rows.get(pid, (0, ""))[1] == name]
        if in_wsl:
            text = run_quiet(["wsl.exe", "--", "ps", "-eo", "args="]).stdout.decode("utf-8", "replace")
            still += [f"{in_wsl} in WSL" for line in text.splitlines() if in_wsl in line]
        if not still or time.monotonic() > end:
            return still
        wait(0.5)


def consoles() -> int:
    """Windows: how many console windows are open. There should be no new ones."""

    if T.system != "windows":
        return 0
    user32, count = ctypes.windll.user32, 0
    name = ctypes.create_unicode_buffer(100)
    for handle in _windows_windows():
        user32.GetClassNameW(ctypes.c_void_p(handle), name, 100)
        count += name.value in ("ConsoleWindowClass", "CASCADIA_HOSTING_WINDOW_CLASS")
    return count


class Viewing:
    """Opens the items of one module and keeps times, programs and pictures."""

    def __init__(self, module: str, label: str, wait_for: str = "", quiet: float = 3.0) -> None:
        self.module, self.label, self.wait_for, self.quiet = module, label, wait_for, quiet
        self.runs: list[dict] = []
        self.programs: dict[int, str] = {}
        T.main.showMinimized()
        self.controller, _seconds = start_qc(module)
        wait(0.8)
        self.space = self.controller.workspace
        self.known = set(windows_now())
        self.consoles = consoles()
        self.base = look()

    def open(self, act, *, only_one: bool = False) -> dict:
        """Do ``act`` (open or next) and watch until the picture stands still."""

        before, started, mark = look(), time.monotonic(), self.last_output()
        act()
        entry = watch(self.base, before, started, float(T.settings.get("limit", 90)),
                      finished=lambda: self.has_said(mark), fetch=self.fetch, quiet=self.quiet)
        entry["item"] = self.controller.workflow.current_easyqcid
        running = children()
        self.programs.update(running)
        entry["pictures"], entry["windows"] = [], []
        now = {handle: title for handle, title in windows_now().items() if handle not in self.known}
        if T.system == "mac":
            now = {pid: name for pid, name in now.items() if pid in running} or now
        entry["placed"] = bool(now)
        for number, (handle, title) in enumerate(list(now.items())[:4]):
            entry["placed"] &= place(handle)
            stand_still()
            name = f"{self.label}_{entry['item']}" + (f"_{number + 1}" if len(now) > 1 else "")
            # Only the window: what lies beside it is not part of the test.
            entry["pictures"].append(self.shot(name, VIEWER_WINDOW if entry["placed"] else VIEWER_AREA))
            entry["windows"].append(title)
        if not now:
            entry["pictures"].append(self.shot(f"{self.label}_{entry['item']}"))
        if consoles() > self.consoles:
            entry["console_windows"] = consoles() - self.consoles
        self.runs.append(entry)
        return entry

    @staticmethod
    def shot(name: str, part: QRect = VIEWER_AREA) -> str:
        return keep(screen_picture().copy(part), name)

    def last_output(self) -> int:
        events = self.controller.workflow.command_output_since(0).events
        return events[-1].sequence if events else 0

    def has_said(self, mark: int) -> bool:
        """Has the viewer written the text that this module waits for, since ``mark``?"""

        if not self.wait_for:
            return True
        events = self.controller.workflow.command_output_since(mark).events
        return self.wait_for in "".join(event.text for event in events)

    def fetch(self) -> None:
        for handle in windows_now():
            if handle not in self.known:
                _put(handle)

    def messages(self) -> list[str]:
        events = self.controller.workflow.command_output_since(0).events
        return [event.text for event in events if "err" in str(event.kind).lower()][-6:]

    def close(self, *, handed_over: bool = False, in_wsl: str = "") -> dict:
        messages = self.messages()
        started = time.monotonic()
        close_qc(self.controller)
        closing = round(time.monotonic() - started, 2)
        rest = [] if handed_over else left_running(self.programs, in_wsl)
        T.main.showNormal()
        T.main.resize(MAIN_SIZE)
        wait(0.3)
        return {"programs": sorted(set(self.programs.values())), "runs": self.runs,
                "close": closing, "left_running": rest, "messages": messages}
