"""The test suite must not write into the developer's real EasyQC folders.

``tests/conftest.py`` points ``EASYQC_LOG_DIR`` at a temporary folder owned by
the pytest session before any EasyQC module is imported, and removes that
folder when the session ends. These checks keep that true for every way of
running pytest, with and without an explicit ``EASYQC_LOG_DIR``.
"""

from __future__ import annotations

import os
from pathlib import Path
import subprocess
import sys
import tempfile

from platformdirs import PlatformDirs

import pytest

from utils.logger import LOG_DIR_ENV, resolve_log_dir


_ROOT = Path(__file__).resolve().parents[1]
_THIS_MODULE = Path(__file__).resolve().relative_to(_ROOT).as_posix()


def _run_nested_pytest(
    tmp_path: Path, *test_names: str, log_dir: str | None = None
) -> subprocess.CompletedProcess[str]:
    """Run tests of this module in a fresh pytest session.

    The session gets ``tmp_path`` as its temporary root, so whatever it leaves
    behind is visible here, and either the given log folder or none at all.
    """
    environment = os.environ.copy()
    environment.pop("PYTEST_ADDOPTS", None)
    environment.pop("PYTEST_PLUGINS", None)
    if log_dir is None:
        environment.pop(LOG_DIR_ENV, None)
    else:
        environment[LOG_DIR_ENV] = log_dir
    environment.update(TMPDIR=str(tmp_path), TEMP=str(tmp_path), TMP=str(tmp_path))
    return subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            *(_THIS_MODULE + "::" + name for name in test_names),
            "-q",
            "-p",
            "no:cacheprovider",
        ],
        cwd=_ROOT,
        env=environment,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
        timeout=300,
    )


def test_session_log_dir_comes_from_the_environment() -> None:
    configured = os.environ.get(LOG_DIR_ENV, "").strip()
    assert configured, (
        f"{LOG_DIR_ENV} is not set: tests/conftest.py must point it at a "
        "temporary folder before the first EasyQC module is imported"
    )

    decision = resolve_log_dir()

    assert decision.problem is None, decision.problem
    assert decision.source == "environment"
    assert decision.path == Path(configured).resolve()


def test_session_log_dir_is_a_temporary_folder_outside_the_user_folders(
    session_log_dir: Path | None,
) -> None:
    if session_log_dir is None:
        pytest.skip(f"the caller set {LOG_DIR_ENV}; that value is kept as it is")
    assert Path(os.environ[LOG_DIR_ENV]) == session_log_dir
    assert session_log_dir.is_dir()

    temporary_root = Path(tempfile.gettempdir()).resolve()
    assert (
        session_log_dir == temporary_root
        or temporary_root in session_log_dir.parents
    )

    user_folders = PlatformDirs("EasyQC", appauthor=False)
    for folder in ("user_log_path", "user_config_path", "user_data_path"):
        real_folder = getattr(user_folders, folder).resolve()
        assert real_folder != session_log_dir
        assert real_folder not in session_log_dir.parents

    # This process imported utils.logger while the variable was already set,
    # so its file sink was opened inside the session folder.
    assert list(session_log_dir.glob("easyqc_*.log"))


def test_explicit_log_dir_is_kept_and_used(tmp_path: Path) -> None:
    explicit = tmp_path / "user-logs"

    completed = _run_nested_pytest(
        tmp_path,
        "test_session_log_dir_comes_from_the_environment",
        log_dir=str(explicit),
    )

    assert completed.returncode == 0, completed.stdout + completed.stderr
    # The nested session imported utils.logger, which wrote into the explicit
    # folder, and the session created no log folder of its own.
    assert list(explicit.glob("easyqc_*.log"))
    assert [entry.name for entry in tmp_path.iterdir()] == ["user-logs"]


def test_session_log_folder_is_temporary_and_removed_afterwards(
    tmp_path: Path,
) -> None:
    completed = _run_nested_pytest(
        tmp_path,
        "test_session_log_dir_comes_from_the_environment",
        "test_session_log_dir_is_a_temporary_folder_outside_the_user_folders",
    )

    assert completed.returncode == 0, completed.stdout + completed.stderr
    # Both checks ran (the second one is skipped only with an explicit value)
    # and placed the session folder under this root; it is gone afterwards.
    assert "2 passed" in completed.stdout
    assert list(tmp_path.iterdir()) == []
