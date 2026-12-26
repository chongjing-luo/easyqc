"""Verify, from inside the image, that it carries the runtime and nothing else.

Checked: only the EasyQC runtime, the ``LICENSE`` of the build context and a
third-party notice per installed package are present under the application
root, and no EasyQC data is anywhere in the image.
Input: the image's own filesystem and three arguments: the application root
(``/opt/easyqc`` in the image), the root of the whole-filesystem scan (``/`` in
the container; a temporary tree when run outside one) and the SHA-256 of the
``LICENSE`` the build context held.
Output: one ``absent`` line per forbidden path, then every violation; exit 0
when the image is clean, exit 1 otherwise, exit 2 on a usage error.
Side effects: none.  The script only reads.  ``packaging/build_docker_image.py``
feeds it to a one-off container on stdin, so it imports nothing beyond the
standard library and mounts nothing.
"""

from __future__ import annotations

from collections.abc import Callable
import hashlib
import importlib.metadata
import os
from pathlib import Path
import re
import sys
import sysconfig


APP_ROOT = Path("/opt/easyqc")
SCAN_ROOT = Path("/")
# Where the packages of the image are installed; the notices must cover them all.
SITE_PACKAGES = Path(sysconfig.get_paths()["purelib"])
LICENSE = "LICENSE"
NOTICES_DIR = "THIRD_PARTY_NOTICES"
# Handed out by the kernel at run time: not part of the image, and walking
# them is slow or worse.
PSEUDO_FILESYSTEMS = frozenset({"proc", "sys", "dev"})

# Everything EasyQC stores for one installation or one project.  None of it is
# needed to run the application, so none of it belongs in an image.
FORBIDDEN_NAMES = (
    "userdata",
    "projects",
    "projects.json",
    "app_settings.json",
    "modules",
    "constant_templates.json",
    "list_generators.json",
    "column_code.json",
    "software_versions.json",
    "custom_functions.json",
    ".env",
    "Claude outputs",
    ".git",
    ".venv",
    "raw",
)
# Names only an EasyQC checkout produces; they are looked for on the whole
# filesystem.  The other names are too generic for that: the base image itself
# ships site-packages/numpy/f2py/tests/src/modules, so ``modules``, ``raw`` and
# the rest are checked against the application root only.
UNIQUE_STATE_NAMES = frozenset(
    {
        "projects.json",
        "app_settings.json",
        "constant_templates.json",
        "list_generators.json",
        "column_code.json",
        "software_versions.json",
        "custom_functions.json",
        "Claude outputs",
    }
)
# The complete application directory of a clean image: the runtime with its
# documentation (of ``docs`` only ``docs/manual``), the LICENSE
# of the build context and the notices the Dockerfile writes for what it installs.
EXPECTED_ENTRIES = frozenset(
    {
        "easyqc.py",
        "requirements.txt",
        "README.md",
        "README.zh-CN.md",
        "core",
        "docs",
        "gui_qt",
        "models",
        "utils",
        LICENSE,
        NOTICES_DIR,
    }
)
CACHE_DIR_NAMES = frozenset({"__pycache__", ".pytest_cache"})


def leak_message(path: str) -> str:
    return f"VIOLATION {path} is EasyQC runtime data and must not be in the image"


def notice_name(dist: importlib.metadata.Distribution) -> str:
    """The file that holds the notice of one installed package.

    The Dockerfile applies the same rule when it writes the notices.
    """

    name, version = dist.metadata["Name"], dist.version
    if not name or not version:
        raise ValueError(f"installed package without Name or Version: {dist.metadata}")
    parts = [re.sub(r"[^A-Za-z0-9._+-]", "_", part) for part in (name, version)]
    return "-".join(parts) + ".txt"


def _is_cache(name: str) -> bool:
    return name in CACHE_DIR_NAMES or name.endswith((".pyc", ".pyo"))


def _record_unreadable(found: list[str]) -> Callable[[OSError], None]:
    """Turn a directory the scan cannot enter into a violation, never a skip."""

    def record(error: OSError) -> None:
        found.append(f"VIOLATION cannot read {error.filename}: {error.strerror}")

    return record


def _application_root_violations(app_root: Path) -> list[str]:
    """Report anything under the application root that is not the runtime."""

    found: list[str] = []
    for directory, subdirectories, files in os.walk(
        app_root, onerror=_record_unreadable(found)
    ):
        for name in sorted(subdirectories + files):
            path = Path(directory) / name
            relative = path.relative_to(app_root)
            if any(part in FORBIDDEN_NAMES for part in relative.parts):
                found.append(leak_message(str(path)))
            elif _is_cache(name):
                found.append(f"VIOLATION {path} is a build or test cache")
            elif name.startswith("."):
                found.append(f"VIOLATION {path} is a hidden entry")
            elif relative.parent == Path(".") and name not in EXPECTED_ENTRIES:
                found.append(f"VIOLATION {path} is not part of the EasyQC runtime")
            elif relative.parent == Path("docs") and name != "manual":
                found.append(f"VIOLATION {path} is not part of the EasyQC runtime")
            else:
                continue
            # One report per offending directory is enough; do not descend.
            if name in subdirectories:
                subdirectories.remove(name)
    return found


def _filesystem_violations(scan_root: Path) -> list[str]:
    """Find EasyQC state files wherever a COPY could have put them."""

    found: list[str] = []
    for directory, subdirectories, files in os.walk(
        scan_root, onerror=_record_unreadable(found)
    ):
        if Path(directory) == scan_root:
            subdirectories[:] = [
                name for name in subdirectories if name not in PSEUDO_FILESYSTEMS
            ]
        for name in sorted(subdirectories + files):
            if name in UNIQUE_STATE_NAMES:
                found.append(leak_message(os.path.join(directory, name)))
    return found


def _license_violation(app_root: Path, license_sha256: str) -> str | None:
    """The image must carry the LICENSE the build context held, unchanged."""

    path = app_root / LICENSE
    if path.is_symlink() or not path.is_file():
        return f"VIOLATION {path} is missing or not a regular file"
    if hashlib.sha256(path.read_bytes()).hexdigest() != license_sha256:
        return f"VIOLATION {path} does not match the LICENSE of the build context"
    return None


def _notices_violations(app_root: Path, site_packages: Path) -> list[str]:
    """Every package installed in the image must have its notice file."""

    notices = app_root / NOTICES_DIR
    if not notices.is_dir():
        return [f"VIOLATION {notices} is missing"]
    if not any(notices.iterdir()):
        return [f"VIOLATION {notices} is empty"]
    if not site_packages.is_dir():
        return [
            f"VIOLATION cannot list the installed packages: {site_packages} is missing"
        ]
    found: list[str] = []
    for dist in importlib.metadata.distributions(path=[str(site_packages)]):
        expected = notices / notice_name(dist)
        if not expected.is_file():
            found.append(
                f"VIOLATION {expected} is missing for the installed package "
                f"{dist.metadata['Name']} {dist.version}"
            )
    return found


def find_violations(
    app_root: str | os.PathLike[str] = APP_ROOT,
    scan_root: str | os.PathLike[str] = SCAN_ROOT,
    *,
    license_sha256: str,
    site_packages: str | os.PathLike[str] | None = None,
) -> list[str]:
    """Return one message per reason the image is not a clean EasyQC image.

    ``license_sha256`` is the digest of the LICENSE the build context held;
    without it a replaced LICENSE could not be told apart.  ``site_packages``
    is where the packages of the image are installed.
    """

    app_root = Path(app_root)
    if not app_root.is_dir():
        return [f"VIOLATION application root {app_root} is missing"]
    violations = _application_root_violations(app_root)
    violations.extend(_filesystem_violations(Path(scan_root)))
    license_violation = _license_violation(app_root, license_sha256)
    if license_violation is not None:
        violations.append(license_violation)
    installed = SITE_PACKAGES if site_packages is None else site_packages
    violations.extend(_notices_violations(app_root, Path(installed)))
    return sorted(set(violations))


def main(argv: list[str] | None = None) -> int:
    arguments = list(sys.argv[1:] if argv is None else argv)
    if len(arguments) != 3:
        print(
            f"usage: {Path(sys.argv[0]).name} APP_ROOT SCAN_ROOT LICENSE_SHA256",
            file=sys.stderr,
        )
        return 2
    app_root, scan_root = Path(arguments[0]), Path(arguments[1])

    violations = find_violations(app_root, scan_root, license_sha256=arguments[2])
    if not app_root.is_dir():
        print(violations[0])
        return 1
    for name in FORBIDDEN_NAMES:
        path = app_root / name
        state = "absent" if not (path.exists() or path.is_symlink()) else "PRESENT"
        print(f"{state} {path}")
    for message in violations:
        print(message)
    if violations:
        print(f"FAIL image contents: {len(violations)} violation(s)")
        return 1
    held = ", ".join(sorted(path.name for path in app_root.iterdir()))
    print(f"PASS image contents: {app_root} holds exactly {held}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
