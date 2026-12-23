from __future__ import annotations

import builtins
import io
import logging
import os
import shutil
import sys
import tempfile
from pathlib import Path

# Qt tests must be safe to run individually on headless CI/workstations. This
# test-only default is applied before pytest-qt creates QApplication; product
# launch never imports tests/conftest.py and therefore keeps the real platform.
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

# EasyQC's logger picks its folder once, when ``utils.logger`` is first
# imported, and the ``viewer-commands`` output of every test follows the same
# variable (core.command_output). Point both at a folder owned by this pytest
# session before any EasyQC module is loaded, so a test run never appends to
# the developer's real log. A caller who set EASYQC_LOG_DIR keeps that value;
# blank counts as unset, as in utils.logger.resolve_log_dir.
_TEST_LOG_DIR: Path | None = None
if not os.environ.get("EASYQC_LOG_DIR", "").strip():
    _TEST_LOG_DIR = Path(tempfile.mkdtemp(prefix="easyqc-pytest-logs-")).resolve()
    os.environ["EASYQC_LOG_DIR"] = str(_TEST_LOG_DIR)

# The project list and templates live in the per-user data directory: give the
# session one of its own, whatever a test starts.
_TEST_DATA_DIR = Path(tempfile.mkdtemp(prefix="easyqc-pytest-data-")).resolve()
os.environ["EASYQC_DATA_ROOT"] = str(_TEST_DATA_DIR)

import pytest


_EASYQC_ROOT = Path(__file__).resolve().parents[1]
_PROTECTED_RUNTIME_ROOTS = (
    _EASYQC_ROOT / "projects.json",
    _EASYQC_ROOT / "projects",
)


def _is_protected_runtime_path(candidate: object) -> bool:
    if isinstance(candidate, int):
        return False
    try:
        raw_path = os.fsdecode(os.fspath(candidate))
    except TypeError:
        return False

    absolute = Path(os.path.abspath(raw_path))
    canonical = Path(os.path.realpath(raw_path))
    return any(
        path == root or root in path.parents
        for path in (absolute, canonical)
        for root in _PROTECTED_RUNTIME_ROOTS
    )


def _reject_protected_runtime_path(operation: str, *candidates: object) -> None:
    for candidate in candidates:
        if _is_protected_runtime_path(candidate):
            raise RuntimeError(
                f"pytest blocked {operation} on protected EasyQC runtime data: "
                f"{os.fspath(candidate)}"
            )


@pytest.fixture(scope="session", autouse=True)
def protect_real_runtime_data():
    """Fail before tests can read or mutate repository/user project state."""

    patcher = pytest.MonkeyPatch()

    original_builtin_open = builtins.open
    original_io_open = io.open
    original_os_open = os.open
    original_listdir = os.listdir
    original_scandir = os.scandir
    path_accessor_type = type(Path._accessor)
    original_path_open = Path._accessor.open
    original_path_listdir = Path._accessor.listdir
    original_path_scandir = Path._accessor.scandir

    def guarded_builtin_open(file, *args, **kwargs):
        _reject_protected_runtime_path("open", file)
        return original_builtin_open(file, *args, **kwargs)

    def guarded_io_open(file, *args, **kwargs):
        _reject_protected_runtime_path("open", file)
        return original_io_open(file, *args, **kwargs)

    def guarded_os_open(path, flags, *args, **kwargs):
        _reject_protected_runtime_path("open", path)
        return original_os_open(path, flags, *args, **kwargs)

    def guarded_listdir(path="."):
        _reject_protected_runtime_path("directory traversal", path)
        return original_listdir(path)

    def guarded_scandir(path="."):
        _reject_protected_runtime_path("directory traversal", path)
        return original_scandir(path)

    def guarded_path_open(path, *args, **kwargs):
        _reject_protected_runtime_path("open", path)
        return original_path_open(path, *args, **kwargs)

    def guarded_path_listdir(path):
        _reject_protected_runtime_path("directory traversal", path)
        return original_path_listdir(path)

    def guarded_path_scandir(path):
        _reject_protected_runtime_path("directory traversal", path)
        return original_path_scandir(path)

    def guard_one_path(name, original):
        def guarded(path, *args, **kwargs):
            _reject_protected_runtime_path(name, path)
            return original(path, *args, **kwargs)

        return guarded

    def guard_two_paths(name, original):
        def guarded(source, destination, *args, **kwargs):
            _reject_protected_runtime_path(name, source, destination)
            return original(source, destination, *args, **kwargs)

        return guarded

    patcher.setattr(builtins, "open", guarded_builtin_open)
    patcher.setattr(io, "open", guarded_io_open)
    patcher.setattr(os, "open", guarded_os_open)
    patcher.setattr(os, "listdir", guarded_listdir)
    patcher.setattr(os, "scandir", guarded_scandir)
    patcher.setattr(
        path_accessor_type,
        "open",
        staticmethod(guarded_path_open),
    )
    patcher.setattr(
        path_accessor_type,
        "listdir",
        staticmethod(guarded_path_listdir),
    )
    patcher.setattr(
        path_accessor_type,
        "scandir",
        staticmethod(guarded_path_scandir),
    )

    for name in (
        "chmod",
        "chown",
        "lchown",
        "makedirs",
        "mkdir",
        "remove",
        "rmdir",
        "truncate",
        "unlink",
        "utime",
    ):
        original = getattr(os, name, None)
        if original is not None:
            patcher.setattr(os, name, guard_one_path(name, original))

    for name in ("link", "rename", "replace", "symlink"):
        original = getattr(os, name, None)
        if original is not None:
            patcher.setattr(os, name, guard_two_paths(name, original))

    for name in ("chmod", "mkdir", "rmdir", "unlink"):
        original = getattr(Path._accessor, name, None)
        if original is not None:
            patcher.setattr(
                path_accessor_type,
                name,
                staticmethod(guard_one_path(name, original)),
            )

    for name in ("link", "rename", "replace", "symlink"):
        original = getattr(Path._accessor, name, None)
        if original is not None:
            patcher.setattr(
                path_accessor_type,
                name,
                staticmethod(guard_two_paths(name, original)),
            )

    yield
    patcher.undo()


def pytest_configure(config):
    config.addinivalue_line(
        "markers",
        "empty_new_project: create projects the way the product does, without "
        "the legacy example module",
    )


@pytest.fixture(autouse=True)
def legacy_example_module(request, monkeypatch):
    """Start each test-created project with the former ``example`` module.

    New projects used to contain an empty ``example`` module, and most tests
    build on it (renaming it into the module they need). The product now
    creates projects without modules; tests of that behaviour are marked
    ``empty_new_project`` and see the real, empty start.
    """

    if request.node.get_closest_marker("empty_new_project"):
        yield
        return
    from core.project_service import ProjectService

    original = ProjectService.new_settings

    def new_settings(self):
        settings = original(self)
        if not settings.get("qcmodule"):
            settings["qcmodule"] = {
                "1": self.default_module("example", "Example").to_legacy_dict()
            }
        return settings

    monkeypatch.setattr(ProjectService, "new_settings", new_settings)
    yield


@pytest.fixture
def easyqc_root() -> Path:
    return _EASYQC_ROOT


@pytest.fixture
def session_log_dir() -> Path | None:
    """The temporary folder this session sends EasyQC's logs to.

    None when the caller set EASYQC_LOG_DIR; that value is then left as it is.
    """
    return _TEST_LOG_DIR


@pytest.fixture
def fixtures_dir(easyqc_root: Path) -> Path:
    return easyqc_root / "tests" / "fixtures"


@pytest.fixture
def sample_project_dir(tmp_path: Path, fixtures_dir: Path) -> Path:
    from core.project_service import ProjectService

    project = ProjectService(tmp_path / "_fixture_projects.json").create(
        "SAMPLE",
        tmp_path,
    )
    project_dir = project.path
    table_dir = project.table_dir
    rating_dir = project.rating_dir / "example" / "rater1"

    rating_dir.mkdir(parents=True)

    shutil.copy2(fixtures_dir / "sample_settings.json", project_dir / "settings_SAMPLE.json")
    shutil.copy2(fixtures_dir / "sample_easyqc_all.csv", table_dir / "easyqc_all.csv")

    source_rating = (
        fixtures_dir
        / "sample_ratings"
        / "example"
        / "rater1"
        / "example-rater1-SUB001.json"
    )
    shutil.copy2(source_rating, rating_dir / source_rating.name)

    return project_dir


def pytest_sessionfinish(session, exitstatus) -> None:
    """Remove the session's own folders once the run is over."""

    shutil.rmtree(_TEST_DATA_DIR, ignore_errors=True)
    if _TEST_LOG_DIR is None:
        return
    # Windows cannot delete a file that is still open, so detach the logger's
    # own sink first. Anything else in the folder was opened by a test.
    easyqc_logger = logging.getLogger("EasyQC")
    for handler in easyqc_logger.handlers[:]:
        if (
            isinstance(handler, logging.FileHandler)
            and Path(handler.baseFilename).parent == _TEST_LOG_DIR
        ):
            easyqc_logger.removeHandler(handler)
            handler.close()
    try:
        shutil.rmtree(_TEST_LOG_DIR)
    except OSError as error:
        # A test that left one of its own files open keeps the folder on
        # Windows. Say so instead of failing a finished run, but never hide it.
        print(
            "Warning: the temporary EasyQC log folder "
            f"{_TEST_LOG_DIR} could not be removed ({error}); "
            "delete it by hand.",
            file=sys.stderr,
        )


@pytest.fixture(autouse=True)
def terminal_environment_reads(monkeypatch):
    """Tests never run the developer's shell startup files.

    The GUI launchers and the settings page read the terminal's variables;
    here only the options asked for are recorded. Tests of the reading itself
    use their own ``TerminalEnvironment``.
    """

    from core.terminal_environment import EnvironmentOptions, terminal_environment

    requests: list[EnvironmentOptions] = []
    monkeypatch.setattr(
        terminal_environment, "start",
        lambda _environ, options=EnvironmentOptions(): requests.append(options),
    )
    yield requests
    terminal_environment.turn_off()
