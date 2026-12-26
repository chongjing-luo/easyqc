"""Build the optional EasyQC application image and verify it before reporting.

Input: the EasyQC source tree and a local Docker daemon.  ``.dockerignore`` is
an allowlist, so only the runtime and ``LICENSE`` ever reach the daemon; the
preflight below refuses to build when that allowlist has been loosened.
Output: one local image ``easyqc:<EASYQC_VERSION>`` that was checked inside a
one-off container for real EasyQC data, for the ``LICENSE`` of the build
context and for a notice per installed package, and smoke-tested with Qt
offscreen.  Nothing is pushed from here and X11 forwarding is not exercised.
Side effects: none in the source tree and none in project data; the build
context is never mounted into a container.

``--verify IMAGE`` runs those same checks on an image that already exists and
builds nothing.  The image workflow uses it on a copy pulled back from the
registry after a push, so that what is verified is what people will download.

    python packaging/build_docker_image.py
    python packaging/build_docker_image.py --verify ghcr.io/OWNER/easyqc:1.4.1
"""

from __future__ import annotations

import argparse
from collections.abc import Callable, Sequence
import hashlib
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import sys
import time


PROJECT_ROOT = Path(__file__).resolve().parents[1]
from build_native_installer import (
    NativeInstallerError,
    normalize_version,
    read_product_version,
)


IMAGE_NAME = "easyqc"
# Mirrors the Dockerfile WORKDIR: where the image keeps the application.
APP_ROOT = "/opt/easyqc"
DOCKERFILE = "packaging/docker/Dockerfile"
DOCKERIGNORE = ".dockerignore"
VERIFY_SCRIPT = Path("packaging") / "docker" / "verify_image_contents.py"
LICENSE = "LICENSE"
# Everything the build context and the application directory may contain.
# ``LICENSE`` is a legal file, not a runtime file: the image states the licence
# of the EasyQC code it carries.  The two README files and ``docs/manual`` are
# what the documentation window shows.
CONTEXT_ALLOWLIST = (
    "LICENSE",
    "README.md",
    "README.zh-CN.md",
    "core",
    "docs/manual",
    "easyqc.py",
    "gui_qt",
    "models",
    "requirements.txt",
    "utils",
)
# Either spelling excludes the whole tree as the first .dockerignore rule.
_DENY_ALL = frozenset({"*", "**"})
# Docker tag bytes: one leading word character, then word characters, dots
# and dashes.  ``+`` is legal in a version and illegal in a tag.
_DOCKER_TAG = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,127}")
# A tag that is the version and nothing else: what --verify may take it from.
_PLAIN_VERSION = re.compile(r"[0-9]+\.[0-9]+\.[0-9]+")
_IMAGE_REPORT = re.compile(r"^(sha256:[0-9a-f]{64}) ([0-9]+)$")


class DockerImageBuildError(ValueError):
    """Raised when the request would build an unsafe or unnamable image."""


def image_tag(version: str) -> str:
    """Return ``easyqc:<version>``, refusing anything Docker cannot tag."""

    if not isinstance(version, str) or _DOCKER_TAG.fullmatch(version) is None:
        raise DockerImageBuildError(
            f"EASYQC_VERSION {version!r} is not a valid Docker image tag"
        )
    return f"{IMAGE_NAME}:{version}"


def require_allowlist_context(dockerignore_text: str) -> None:
    """Refuse any context rules other than exclude-everything plus the runtime."""

    rules = [
        line.strip()
        for line in dockerignore_text.splitlines()
        if line.strip() and not line.lstrip().startswith("#")
    ]
    if not rules or rules[0] not in _DENY_ALL:
        raise DockerImageBuildError(
            ".dockerignore must start with '**' and re-include only the "
            "EasyQC runtime; the repository holds real QC data"
        )
    for rule in rules[1:]:
        if not rule.startswith("!"):
            continue
        name = rule[1:].removesuffix("/**").removesuffix("/*")
        if name not in CONTEXT_ALLOWLIST:
            raise DockerImageBuildError(
                f".dockerignore re-includes {name!r}, which is not EasyQC runtime"
            )


def _validated_tag(project_root: Path) -> str:
    for relative in (DOCKERFILE, DOCKERIGNORE):
        if not (project_root / relative).is_file():
            raise DockerImageBuildError(f"missing build input: {relative}")
    _require_check_inputs(project_root)
    require_allowlist_context(
        (project_root / DOCKERIGNORE).read_text(encoding="utf-8")
    )
    try:
        version = read_product_version(project_root)
    except NativeInstallerError as exc:
        raise DockerImageBuildError(str(exc)) from exc
    return image_tag(version)


def _require_check_inputs(project_root: Path) -> None:
    """What a check of any image reads from the source tree: the script fed to
    the container and the ``LICENSE`` its digest is compared with."""

    verify_script = project_root / VERIFY_SCRIPT
    if not verify_script.is_file():
        raise DockerImageBuildError(f"missing build input: {VERIFY_SCRIPT}")
    licence = project_root / LICENSE
    if not licence.exists():
        raise DockerImageBuildError(f"missing build input: {LICENSE}")
    if licence.is_symlink() or not licence.is_file():
        raise DockerImageBuildError(f"build input is not a regular file: {LICENSE}")


def _expected_version(image: str, version: str | None) -> str:
    """The version an image to verify must report.

    The option says it; without the option the tag of the image does, when the
    tag is a version — ``ghcr.io/OWNER/easyqc:1.4.1``.  ``latest``, ``edge`` or
    a tag with a commit appended does not say it, and an image with no tag
    named names ``latest`` without saying so: each is refused.
    """

    _name, separator, tag = image.rsplit("/", 1)[-1].partition(":")
    if not separator or not tag:
        raise DockerImageBuildError(f"{image!r} must name one tag, as in {image}:1.4.1")
    if version is None:
        if _PLAIN_VERSION.fullmatch(tag) is None:
            raise DockerImageBuildError(
                f"the tag {tag!r} of {image!r} does not say the version; pass --version X.Y.Z"
            )
        version = tag
    try:
        return normalize_version(version)
    except NativeInstallerError as exc:
        raise DockerImageBuildError(f"--version {version!r}: {exc}") from exc


def _license_digest(project_root: Path) -> str:
    """SHA-256 of the LICENSE the build context is about to deliver."""

    return hashlib.sha256((project_root / LICENSE).read_bytes()).hexdigest()


def _echo(stream: str | None) -> None:
    if stream:
        print(stream.rstrip("\n"), flush=True)


def _step(
    step: str,
    runner: Callable[..., subprocess.CompletedProcess[str]],
    command: list[str],
    *,
    streamed: bool = False,
    **kwargs: object,
) -> subprocess.CompletedProcess[str] | None:
    """Run one docker command; print PASS/FAIL and return None when it failed."""

    print(f"RUN {step}: {shlex.join(command)}", flush=True)
    completed = runner(
        command, text=True, check=False, capture_output=not streamed, **kwargs
    )
    if completed.returncode != 0:
        print(f"FAIL {step} (exit {completed.returncode})", flush=True)
        _echo(completed.stdout)
        _echo(completed.stderr)
        return None
    print(f"PASS {step}", flush=True)
    return completed


def build_image(
    *,
    project_root: Path = PROJECT_ROOT,
    docker: str = "docker",
    runner: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
) -> int:
    """Build, verify and smoke one image; return 0, 1 for a step, or 2 for preflight."""

    project_root = Path(project_root)
    try:
        tag = _validated_tag(project_root)
    except DockerImageBuildError as error:
        print(f"ERROR docker image preflight: {error}", file=sys.stderr)
        return 2
    build_started = time.monotonic()
    if _step(
        "build",
        runner,
        [docker, "build", "--file", DOCKERFILE, "--tag", tag, "."],
        streamed=True,
        cwd=project_root,
    ) is None:
        return 1
    print(f"INFO build time: {time.monotonic() - build_started:.1f} s", flush=True)
    return verify_image(
        tag,
        tag.partition(":")[2],
        project_root=project_root,
        docker=docker,
        runner=runner,
    )


def verify_image(
    tag: str,
    version: str,
    *,
    project_root: Path = PROJECT_ROOT,
    docker: str = "docker",
    runner: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
) -> int:
    """Check one image that already exists, as a fresh build is checked: what
    it holds, an offscreen import of the window, the version it reports and its
    size.  Return 0, 1 for a step, or 2 for preflight; build nothing."""

    project_root = Path(project_root)
    try:
        _require_check_inputs(project_root)
    except DockerImageBuildError as error:
        print(f"ERROR docker image preflight: {error}", file=sys.stderr)
        return 2
    verify_script = (project_root / VERIFY_SCRIPT).read_text(encoding="utf-8")
    started = time.monotonic()

    # The content check is fed on stdin: no repository path, no data directory
    # and no network is ever attached to the container.  Its arguments are the
    # application root, the whole filesystem and the digest of the build
    # context's LICENSE, so a replaced or missing LICENSE in the image is
    # reported.  The image entrypoint is easyqc.py, so python is named as the
    # entrypoint for this one run, and it runs as root so that the scan cannot
    # skip an unreadable directory.
    if _step(
        "verify",
        runner,
        [
            docker, "run", "--rm", "--interactive", "--network", "none",
            "--user", "root", "--entrypoint", "python", tag, "-",
            APP_ROOT, "/", _license_digest(project_root),
        ],
        input=verify_script,
    ) is None:
        return 1
    if _step(
        "import",
        runner,
        [
            docker, "run", "--rm", "--network", "none", "--entrypoint", "python",
            "--workdir", APP_ROOT,
            "--env", "QT_QPA_PLATFORM=offscreen",
            tag, "-c", "import gui_qt.main_window",
        ],
    ) is None:
        return 1
    # Here the argument goes to the entrypoint: easyqc.py --version.
    reported = _step(
        "version",
        runner,
        [docker, "run", "--rm", "--network", "none", tag, "--version"],
    )
    if reported is None:
        return 1
    if reported.stdout.strip() != version:
        print(
            f"FAIL version (image reports {reported.stdout.strip()!r}, "
            f"expected {version!r})",
            flush=True,
        )
        return 1
    inspected = _step(
        "inspect",
        runner,
        [docker, "image", "inspect", "--format", "{{.Id}} {{.Size}}", tag],
    )
    if inspected is None:
        return 1
    match = _IMAGE_REPORT.fullmatch(inspected.stdout.strip())
    if match is None:
        print(f"FAIL inspect (unexpected answer: {inspected.stdout.strip()!r})", flush=True)
        return 1
    image_id, size = match.groups()
    print(
        f"INFO image: {tag} {image_id} {size} bytes "
        f"({int(size) / 1024**3:.2f} GiB), total {time.monotonic() - started:.1f} s",
        flush=True,
    )
    print(f"PASS docker image {tag}", flush=True)
    print(
        "X11 forwarding was not exercised: see "
        "docs/manual/en/11-install.md for the "
        "docker run command.",
        flush=True,
    )
    return 0


def main(
    argv: Sequence[str] | None = None,
    *,
    project_root: Path = PROJECT_ROOT,
    runner: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
) -> int:
    parser = argparse.ArgumentParser(
        description="Build and verify the optional EasyQC Docker image."
    )
    parser.add_argument(
        "--verify",
        metavar="IMAGE",
        help="build nothing: check this image, already on the computer, as a fresh build is checked",
    )
    parser.add_argument(
        "--version",
        help="with --verify: the version the image must report; taken from the tag of IMAGE when that is X.Y.Z",
    )
    args = parser.parse_args(argv)
    docker = shutil.which("docker")
    if docker is None:
        print(
            "ERROR docker image preflight: docker executable not found on PATH",
            file=sys.stderr,
        )
        return 2
    if args.verify is None:
        if args.version is not None:
            print(
                "ERROR docker image preflight: --version says what --verify expects; it goes with --verify",
                file=sys.stderr,
            )
            return 2
        return build_image(project_root=project_root, docker=docker, runner=runner)
    try:
        version = _expected_version(args.verify, args.version)
    except DockerImageBuildError as error:
        print(f"ERROR docker image preflight: {error}", file=sys.stderr)
        return 2
    return verify_image(
        args.verify, version, project_root=project_root, docker=docker, runner=runner
    )


if __name__ == "__main__":
    raise SystemExit(main())
