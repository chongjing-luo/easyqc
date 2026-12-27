"""The automatic test. Runs inside EasyQC: EasyQC --script inside.py settings.json

run_test.py writes settings.json and starts this. The parts:

case       the application example of the article, step by step
functions  every other function that the article names
viewers    all example modules of the documentation, with times and pictures
"""

import platform
import sys
import time
from pathlib import Path

SHOWN_AT = time.time()
sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.dont_write_bytecode = True

import tools  # noqa: E402
from PySide6.QtGui import QGuiApplication  # noqa: E402

tools.begin(window, arguments[0])  # noqa: F821 - both given by EasyQC
from tools import MAIN_SIZE, T, save_results, set_language, settle, step, wait  # noqa: E402

screen = QGuiApplication.primaryScreen()
T.results.update(
    window_shown_at=SHOWN_AT,
    python=platform.python_version(),
    released_package=bool(getattr(sys, "frozen", False)),
    screen={
        "points": [screen.geometry().width(), screen.geometry().height()],
        "pixels_per_point": screen.devicePixelRatio(),
        "screens": len(QGuiApplication.screens()),
        "platform": QGuiApplication.platformName(),
    },
)
T.main.move(screen.availableGeometry().topLeft())
T.main.resize(MAIN_SIZE)
set_language(T.settings.get("language", "en"))
wait(1.0)
settle()
if "case" in T.settings["parts"]:
    import case

    for number, title, action, paper in case.STEPS:
        step(number, title, action, paper)
if "functions" in T.settings["parts"]:
    import functions

    for number, title, action, paper in functions.STEPS:
        step(number, title, action, paper)
if "viewers" in T.settings["parts"]:
    import viewers

    for number, title, action in viewers.steps():
        step(number, title, action)
T.results["finished"] = True
save_results()
