"""``easyqc --script FILE``: run a Python file inside EasyQC, then quit.

For testing an installed EasyQC: the file works with the real windows, the same
way on every system, without anything added to the package. It sees

* ``window``: the main window, already shown,
* ``app``: the QApplication,
* ``arguments``: what stood behind the file on the command line.
"""

from __future__ import annotations

import traceback
from collections.abc import Sequence
from pathlib import Path

from utils.logger import log_error


def run_script(path: Path, arguments: Sequence[str], *, window, app) -> None:
    """Run the file and leave the event loop: 0, its own exit code, or 1."""

    code = 0
    try:
        source = Path(path).read_text(encoding="utf-8")
        exec(  # the user names this file on the command line
            compile(source, str(path), "exec"),
            {
                "__name__": "__main__",
                "__file__": str(path),
                "window": window,
                "app": app,
                "arguments": list(arguments),
            },
        )
    except SystemExit as leaving:
        code = leaving.code if isinstance(leaving.code, int) else int(bool(leaving.code))
    except Exception:
        log_error(
            f"The script {path} failed:\n{traceback.format_exc()}",
            "Script",
            show_popup=False,
        )
        code = 1
    app.exit(code)
