"""Resolve writable EasyQC application state without changing project paths."""

from __future__ import annotations

from collections.abc import Mapping
import os
from pathlib import Path
import re
import shutil
import tempfile

from platformdirs import PlatformDirs


_VERSION = re.compile(
    r"^[0-9]+\.[0-9]+\.[0-9]+(?:[-+][A-Za-z0-9][A-Za-z0-9.-]*)?$"
)
_DATA_ROOT_ENV = "EASYQC_DATA_ROOT"
# The one folder of a source checkout that holds data; git ignores it.
CHECKOUT_DATA_FOLDER = "userdata"
# What EasyQC keeps between runs, besides the projects themselves.
# The project list comes last: it marks a finished move, see below.
STATE_ENTRIES = (
    "app_settings.json",
    "constant_templates.json",
    "custom_functions.json",
    "list_generators.json",
    "column_code.json",
    "software_versions.json",
    "modules",
    "projects.json",
)


class ApplicationPathError(ValueError):
    """Raised when application-state location cannot be resolved safely."""


def resolve_application_state_root(
    *,
    version: str,
    frozen: bool,
    source_root: str | os.PathLike[str],
    environment: Mapping[str, str] | None = None,
    user_data_root: str | os.PathLike[str] | None = None,
) -> Path:
    """Return the non-project state root for one EasyQC installation.

    A source checkout keeps it in its own ``userdata`` folder.  The folder of
    an installed application can be read-only, so that one uses a
    version-isolated folder in the per-user data directory.  The function only
    resolves a path; creation is deferred to the services that actually write
    state.
    """

    if not isinstance(version, str) or _VERSION.fullmatch(version) is None:
        raise ApplicationPathError("application version is invalid")
    active_environment = os.environ if environment is None else environment
    override = active_environment.get(_DATA_ROOT_ENV)
    if override is not None:
        return _canonical_absolute_override(override)
    if not frozen:
        return Path(source_root).resolve(strict=False) / CHECKOUT_DATA_FOLDER

    if user_data_root is None:
        base = Path(
            PlatformDirs("EasyQC", appauthor=False).user_data_path
        ).resolve(strict=False)
    else:
        base = Path(user_data_root).resolve(strict=False)
    if not base.is_absolute():
        raise ApplicationPathError("per-user data root must be absolute")
    return base / f"native-{version}"


def bring_state_from_source_folder(
    source_root: str | os.PathLike[str], state_root: str | os.PathLike[str]
) -> tuple[str, ...]:
    """Copy the state that checkouts up to 1.4.0 kept beside ``easyqc.py``.

    Input: the program folder and the data folder.
    Output: the names that were copied; none when the data folder already
    has a project list, or when there is nothing to bring.
    Side effects: what is missing in ``state_root`` is copied there, each entry
    completely or not at all; the originals stay where they are.  The project
    list is copied last, so an interrupted copy is continued at the next start.
    Failure: ``ApplicationPathError`` names the file.  Starting with an empty
    project list instead would look like lost projects.
    """

    source, target = Path(source_root), Path(state_root)
    if (target / STATE_ENTRIES[-1]).exists():
        return ()
    brought = []
    for name in STATE_ENTRIES:
        old, new = source / name, target / name
        if not old.exists() or new.exists():
            continue
        try:
            target.mkdir(parents=True, exist_ok=True)
            with tempfile.TemporaryDirectory(prefix=".bring-", dir=target) as folder:
                copied = Path(folder) / name
                if old.is_dir():
                    shutil.copytree(old, copied)
                else:
                    shutil.copy2(old, copied)
                os.replace(copied, new)
        except OSError as error:
            raise ApplicationPathError(
                f"Cannot copy {old} to {new}: {error}"
            ) from error
        brought.append(name)
    return tuple(brought)


def _canonical_absolute_override(value: str) -> Path:
    if not isinstance(value, str) or not value or "\x00" in value:
        raise ApplicationPathError(f"{_DATA_ROOT_ENV} must be a non-empty path")
    candidate = Path(value).expanduser()
    if not candidate.is_absolute():
        raise ApplicationPathError(f"{_DATA_ROOT_ENV} must be absolute")
    resolved = candidate.resolve(strict=False)
    if os.path.normcase(str(candidate)) != os.path.normcase(str(resolved)):
        raise ApplicationPathError(f"{_DATA_ROOT_ENV} must be canonical")
    return resolved


__all__ = [
    "CHECKOUT_DATA_FOLDER",
    "ApplicationPathError",
    "STATE_ENTRIES",
    "bring_state_from_source_folder",
    "resolve_application_state_root",
]
