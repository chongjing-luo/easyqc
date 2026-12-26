"""``easyqc --script FILE`` works with the real windows and then quits."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


def _run(tmp_path, source: str | None, *arguments: str):
    script = tmp_path / "check.py"
    if source is not None:
        script.write_text(source, encoding="utf-8")
    return subprocess.run(
        [sys.executable, str(ROOT / "easyqc.py"), "--script", str(script), *arguments],
        cwd=tmp_path,
        env={
            **os.environ,
            "QT_QPA_PLATFORM": "offscreen",
            "EASYQC_DATA_ROOT": str((tmp_path / "data").resolve()),
            "EASYQC_SETTINGS_DIR": str(tmp_path / "settings"),
            "EASYQC_LOG_DIR": str(tmp_path / "logs"),
        },
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=120,
    )


def test_a_script_gets_the_window_and_its_arguments(tmp_path) -> None:
    done = _run(
        tmp_path,
        "from pathlib import Path\n"
        "assert window.isVisible()\n"
        "Path(arguments[0]).write_text(type(window).__name__ + ' ' + arguments[1])\n",
        str(tmp_path / "seen.txt"),
        "second",
    )

    assert done.returncode == 0, done.stderr
    assert (tmp_path / "seen.txt").read_text() == "QtMainWindow second"


@pytest.mark.parametrize(
    ("source", "code"), [("raise SystemExit(7)\n", 7), ("1 / 0\n", 1)]
)
def test_the_exit_code_is_that_of_the_script(tmp_path, source, code) -> None:
    done = _run(tmp_path, source)

    assert done.returncode == code
    logged = "".join(p.read_text(encoding="utf-8") for p in (tmp_path / "logs").glob("*.log"))
    assert ("ZeroDivisionError" in logged) is (code == 1)


def test_a_script_that_is_not_there_is_an_error(tmp_path) -> None:
    done = _run(tmp_path, None)

    assert done.returncode == 1
    assert "check.py" in done.stdout
