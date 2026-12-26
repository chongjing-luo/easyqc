"""The optional Docker image entry must ship only the EasyQC runtime.

Two boundaries are under test: what leaves the source tree as build context,
and what the finished image is allowed to contain.  Real project data
(``projects/``, ``projects.json``, ``Claude outputs/``, ...) lives beside
``build.py``, so both boundaries are checked against the real repository
files as well as against synthetic trees.
"""

from __future__ import annotations

import hashlib
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import sys
import tarfile
import time
import types

import pytest

import build as build_script
import build_docker_image


EASYQC_ROOT = Path(__file__).resolve().parents[2]
DOCKERIGNORE = EASYQC_ROOT / ".dockerignore"
DOCKERFILE = EASYQC_ROOT / "packaging" / "docker" / "Dockerfile"
VERIFY_SCRIPT = EASYQC_ROOT / "packaging" / "docker" / "verify_image_contents.py"
RUNTIME_ALLOWLIST = {
    "easyqc.py",
    "requirements.txt",
    "core",
    "gui_qt",
    "models",
    "utils",
}
# The build context also carries LICENSE: a legal file, not a runtime file.
# The two README files and docs/manual are what the documentation window shows.
DOCUMENTS = {"README.md", "README.zh-CN.md", "docs/manual"}
CONTEXT_ALLOWLIST = RUNTIME_ALLOWLIST | DOCUMENTS | {"LICENSE"}
# The application directory of a clean image: the context plus the notices the
# Dockerfile writes for what it installs.
IMAGE_ENTRIES = (CONTEXT_ALLOWLIST - {"docs/manual"}) | {"docs", "THIRD_PARTY_NOTICES"}
NOTICES_DIR = "THIRD_PARTY_NOTICES"
LICENSE_TEXT = "EasyQC licence text for the tests, not the real one\n"
LICENSE_SHA256 = hashlib.sha256(LICENSE_TEXT.encode("utf-8")).hexdigest()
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


class _ScriptedRunner:
    """Record every command and answer with one scripted result per step."""

    def __init__(self, *results: subprocess.CompletedProcess | int | None):
        self.results = list(results)
        self.calls: list[tuple[list[str], dict[str, object]]] = []

    def __call__(self, command, **kwargs):
        self.calls.append((list(command), kwargs))
        result = self.results.pop(0) if self.results else None
        if result is None:
            result = subprocess.CompletedProcess(command, 0, stdout="", stderr="")
        elif isinstance(result, int):
            result = subprocess.CompletedProcess(command, result, stdout="", stderr="")
        return result


@pytest.fixture
def docker_project(tmp_path: Path) -> Path:
    """A self-contained source tree: the entry reads it, never the real one."""

    root = tmp_path / "source with spaces"
    (root / "packaging" / "docker").mkdir(parents=True)
    (root / "easyqc.py").write_text(
        'raise RuntimeError("must not execute")\nEASYQC_VERSION = "3.4.5"\n',
        encoding="utf-8",
    )
    (root / "requirements.txt").write_text("numpy\n", encoding="utf-8")
    (root / "LICENSE").write_text(LICENSE_TEXT, encoding="utf-8")
    (root / "packaging" / "docker" / "Dockerfile").write_text("FROM scratch\n", encoding="utf-8")
    (root / ".dockerignore").write_text(
        "**\n!easyqc.py\n!requirements.txt\n", encoding="utf-8"
    )
    shutil.copyfile(VERIFY_SCRIPT, root / "packaging" / "docker" / "verify_image_contents.py")
    return root


def _verifier():
    """Run docker/verify_image_contents.py by path the way the image does.

    The image is fed the text on stdin (``python -``), so the test compiles the
    text too and leaves no bytecode cache in the new ``docker/`` directory.
    """

    module = types.ModuleType("easyqc_verify_image_contents")
    module.__file__ = str(VERIFY_SCRIPT)
    source = VERIFY_SCRIPT.read_text(encoding="utf-8")
    exec(compile(source, str(VERIFY_SCRIPT), "exec"), module.__dict__)
    return module


def _runtime_tree(app_root: Path) -> Path:
    """The exact layout a clean image is expected to carry."""

    for package in ("core", "gui_qt", "models", "utils"):
        (app_root / package).mkdir(parents=True)
        (app_root / package / "__init__.py").write_text("", encoding="utf-8")
    (app_root / "easyqc.py").write_text('EASYQC_VERSION = "3.4.5"\n', encoding="utf-8")
    (app_root / "requirements.txt").write_text("numpy\n", encoding="utf-8")
    (app_root / "LICENSE").write_text(LICENSE_TEXT, encoding="utf-8")
    (app_root / "docs" / "manual").mkdir(parents=True)
    for document in ("README.md", "README.zh-CN.md", "docs/manual/README.md"):
        (app_root / document).write_text("# EasyQC\n", encoding="utf-8")
    (app_root / NOTICES_DIR).mkdir()
    for name, version, licence in (
        ("alpha", "1.0", "MIT"),
        ("beta", "2.0", "BSD 3-Clause License"),
    ):
        _write_distribution(
            _site_packages(app_root), name, version, f"License: {licence}\n",
            {"LICENSE": f"The {name} licence text\n"},
        )
        (app_root / NOTICES_DIR / f"{name}-{version}.txt").write_text(
            f"{name} {version}\nLicense: {licence}\n", encoding="utf-8"
        )
    return app_root


def _site_packages(app_root: Path) -> Path:
    """Where the fake image laid out by _runtime_tree keeps its packages."""

    return app_root.parent / "site-packages"


def _write_distribution(
    site: Path, name: str, version: str, metadata: str, files: dict[str, str] = {}
) -> Path:
    """Lay out one installed package the way importlib.metadata finds it."""

    info = site / f"{name}-{version}.dist-info"
    info.mkdir(parents=True)
    (info / "METADATA").write_text(
        f"Name: {name}\nVersion: {version}\n{metadata}", encoding="utf-8"
    )
    for relative, text in files.items():
        (info / relative).parent.mkdir(parents=True, exist_ok=True)
        (info / relative).write_text(text, encoding="utf-8")
    return info


def _violations(
    verifier, app_root: Path, scan_root: Path, license_sha256: str = LICENSE_SHA256
) -> list[str]:
    """find_violations over a tree laid out by _runtime_tree."""

    return verifier.find_violations(
        app_root, scan_root,
        license_sha256=license_sha256, site_packages=_site_packages(app_root),
    )


# ---------------------------------------------------------------------------
# build_image: build, verify, smoke and report one local image
# ---------------------------------------------------------------------------
def test_build_runs_build_verify_smoke_and_inspect_in_order(
    docker_project: Path, capsys
) -> None:
    tag = "easyqc:3.4.5"
    runner = _ScriptedRunner(
        None,  # docker build
        None,  # container content check
        None,  # import smoke
        subprocess.CompletedProcess([], 0, stdout="3.4.5\n", stderr=""),
        subprocess.CompletedProcess(
            [], 0, stdout=f"sha256:{'a' * 64} 1234567\n", stderr=""
        ),
    )

    result = build_docker_image.build_image(
        project_root=docker_project, docker="/controlled/docker", runner=runner
    )

    assert result == 0
    commands = [command for command, _kwargs in runner.calls]
    assert commands[0] == [
        "/controlled/docker", "build", "--file", "packaging/docker/Dockerfile", "--tag", tag, ".",
    ]
    # The image's entrypoint is easyqc.py itself, so any other program (here:
    # the content check and the import smoke) must be named explicitly.  The
    # content check runs as root so that no directory of the image is skipped.
    assert commands[1] == [
        "/controlled/docker", "run", "--rm", "--interactive", "--network", "none",
        "--user", "root", "--entrypoint", "python", tag, "-",
        build_docker_image.APP_ROOT, "/", LICENSE_SHA256,
    ]
    assert commands[2] == [
        "/controlled/docker", "run", "--rm", "--network", "none",
        "--entrypoint", "python",
        "--workdir", build_docker_image.APP_ROOT,
        "--env", "QT_QPA_PLATFORM=offscreen",
        tag, "-c", "import gui_qt.main_window",
    ]
    assert commands[3] == ["/controlled/docker", "run", "--rm", "--network", "none", tag, "--version"]
    assert commands[4] == [
        "/controlled/docker", "image", "inspect", "--format", "{{.Id}} {{.Size}}", tag,
    ]
    assert len(commands) == 5
    # The container check is the repository's own script, fed on stdin, so no
    # repository path has to be mounted into the container.  It is told where
    # to look and the digest of the LICENSE the build context holds.
    assert runner.calls[1][1]["input"] == (
        docker_project / "packaging" / "docker" / "verify_image_contents.py"
    ).read_text(encoding="utf-8")
    assert commands[1][-3:] == [build_docker_image.APP_ROOT, "/", LICENSE_SHA256]
    assert runner.calls[0][1]["cwd"] == docker_project
    assert runner.calls[0][1]["capture_output"] is False
    for _command, kwargs in runner.calls:
        assert kwargs["check"] is False
        assert "shell" not in kwargs
    output = capsys.readouterr().out
    for step in ("build", "verify", "import", "version", "inspect"):
        assert f"PASS {step}" in output
    assert "FAIL" not in output
    # The size report is what docker answered, echoed back for the build log.
    assert f"sha256:{'a' * 64} 1234567 bytes" in output


def test_build_checks_the_image_license_against_the_build_context(
    docker_project: Path,
) -> None:
    """The digest given to the verifier is the LICENSE the context delivers."""

    def digest_given_to_the_verifier() -> str:
        runner = _ScriptedRunner(
            None, None, None,
            subprocess.CompletedProcess([], 0, stdout="3.4.5\n", stderr=""),
            subprocess.CompletedProcess([], 0, stdout=f"sha256:{'a' * 64} 1\n", stderr=""),
        )
        assert build_docker_image.build_image(
            project_root=docker_project, docker="docker", runner=runner
        ) == 0
        return runner.calls[1][0][-1]

    assert digest_given_to_the_verifier() == LICENSE_SHA256
    replacement = "A different licence text\n"
    (docker_project / "LICENSE").write_text(replacement, encoding="utf-8")
    assert digest_given_to_the_verifier() == hashlib.sha256(
        replacement.encode("utf-8")
    ).hexdigest()


def test_verify_step_hands_the_verifier_arguments_it_accepts(
    docker_project: Path, tmp_path: Path, monkeypatch, capsys
) -> None:
    """Play the verify command the way the container runs it: ``python - <args>``
    with the repository's script on stdin.  The arguments after ``-`` are the
    verifier's own; only the two roots are moved onto a temporary tree."""

    runner = _ScriptedRunner(
        None, None, None,
        subprocess.CompletedProcess([], 0, stdout="3.4.5\n", stderr=""),
        subprocess.CompletedProcess([], 0, stdout=f"sha256:{'a' * 64} 1\n", stderr=""),
    )
    assert build_docker_image.build_image(
        project_root=docker_project, docker="docker", runner=runner
    ) == 0
    command, kwargs = runner.calls[1]
    app_root = _runtime_tree(tmp_path / "opt" / "easyqc")
    roots = {build_docker_image.APP_ROOT: str(app_root), "/": str(tmp_path)}
    arguments = [
        roots.get(argument, argument)
        for argument in command[command.index("-") + 1:]
    ]

    verifier = types.ModuleType("easyqc_verify_image_contents")
    exec(compile(kwargs["input"], str(VERIFY_SCRIPT), "exec"), verifier.__dict__)
    monkeypatch.setattr(verifier, "SITE_PACKAGES", _site_packages(app_root))
    monkeypatch.setattr(sys, "argv", ["-", *arguments])

    assert verifier.main() == 0
    assert "PASS image contents" in capsys.readouterr().out
    (app_root / "LICENSE").write_text("A different licence text\n", encoding="utf-8")
    assert verifier.main() == 1


def test_failed_docker_build_stops_before_any_container_runs(
    docker_project: Path, capsys
) -> None:
    runner = _ScriptedRunner(1)

    result = build_docker_image.build_image(
        project_root=docker_project, docker="docker", runner=runner
    )

    assert result == 1
    assert len(runner.calls) == 1
    assert "FAIL build" in capsys.readouterr().out


def test_verification_failure_is_reported_and_stops_before_smoke(
    docker_project: Path, capsys
) -> None:
    runner = _ScriptedRunner(
        None,
        subprocess.CompletedProcess(
            [], 1, stdout="VIOLATION /opt/easyqc/projects.json exists\n", stderr="",
        ),
    )

    result = build_docker_image.build_image(
        project_root=docker_project, docker="docker", runner=runner
    )

    assert result == 1
    assert len(runner.calls) == 2
    output = capsys.readouterr().out
    assert "FAIL verify" in output
    assert "/opt/easyqc/projects.json exists" in output


def test_import_and_version_smoke_failures_show_the_container_output(
    docker_project: Path, capsys
) -> None:
    import_failure = _ScriptedRunner(
        None,
        None,
        subprocess.CompletedProcess([], 1, stdout="", stderr="ImportError: libGL.so.1\n"),
    )
    assert build_docker_image.build_image(
        project_root=docker_project, docker="docker", runner=import_failure
    ) == 1
    assert len(import_failure.calls) == 3
    output = capsys.readouterr().out
    assert "FAIL import" in output
    assert "ImportError: libGL.so.1" in output

    wrong_version = _ScriptedRunner(
        None, None, None,
        subprocess.CompletedProcess([], 0, stdout="0.0.0\n", stderr=""),
    )
    assert build_docker_image.build_image(
        project_root=docker_project, docker="docker", runner=wrong_version
    ) == 1
    assert len(wrong_version.calls) == 4
    output = capsys.readouterr().out
    assert "FAIL version" in output
    assert "0.0.0" in output and "3.4.5" in output


@pytest.mark.parametrize(
    "inspect_answer",
    [
        1,                                                   # docker inspect failed
        subprocess.CompletedProcess([], 0, stdout="", stderr=""),   # nothing to report
        subprocess.CompletedProcess([], 0, stdout="not an image\n", stderr=""),
    ],
)
def test_unreadable_size_report_is_a_failure_not_a_silent_success(
    docker_project: Path, capsys, inspect_answer
) -> None:
    runner = _ScriptedRunner(
        None,
        None,
        None,
        subprocess.CompletedProcess([], 0, stdout="3.4.5\n", stderr=""),
        inspect_answer,
    )

    result = build_docker_image.build_image(
        project_root=docker_project, docker="docker", runner=runner
    )

    assert result == 1
    assert "FAIL inspect" in capsys.readouterr().out


# ---------------------------------------------------------------------------
# verify_image: the checks of a fresh build, run on an image that already exists
# ---------------------------------------------------------------------------
PUBLISHED = "ghcr.io/example/easyqc:3.4.5"


def _clean_answers(version: str = "3.4.5") -> _ScriptedRunner:
    """What docker answers for an image that holds what it should."""

    return _ScriptedRunner(
        None,  # container content check
        None,  # import smoke
        subprocess.CompletedProcess([], 0, stdout=f"{version}\n", stderr=""),
        subprocess.CompletedProcess(
            [], 0, stdout=f"sha256:{'a' * 64} 1234567\n", stderr=""
        ),
    )


def test_verify_image_checks_an_existing_image_and_builds_nothing(
    docker_project: Path, capsys
) -> None:
    """The workflow pushes an image, throws away its local copy and pulls back
    what the registry holds; that copy is checked as a fresh build is, and
    nothing is built."""

    runner = _clean_answers()

    result = build_docker_image.verify_image(
        PUBLISHED, "3.4.5",
        project_root=docker_project, docker="/controlled/docker", runner=runner,
    )

    assert result == 0
    commands = [command for command, _kwargs in runner.calls]
    assert [command[1] for command in commands] == ["run", "run", "run", "image"]
    assert commands[0] == [
        "/controlled/docker", "run", "--rm", "--interactive", "--network", "none",
        "--user", "root", "--entrypoint", "python", PUBLISHED, "-",
        build_docker_image.APP_ROOT, "/", LICENSE_SHA256,
    ]
    assert commands[1][:-2] == [
        "/controlled/docker", "run", "--rm", "--network", "none",
        "--entrypoint", "python", "--workdir", build_docker_image.APP_ROOT,
        "--env", "QT_QPA_PLATFORM=offscreen", PUBLISHED,
    ]
    assert commands[1][-2:] == ["-c", "import gui_qt.main_window"]
    assert commands[2] == [
        "/controlled/docker", "run", "--rm", "--network", "none", PUBLISHED, "--version",
    ]
    assert commands[3] == [
        "/controlled/docker", "image", "inspect", "--format", "{{.Id}} {{.Size}}", PUBLISHED,
    ]
    output = capsys.readouterr().out
    for step in ("verify", "import", "version", "inspect"):
        assert f"PASS {step}" in output
    assert f"PASS docker image {PUBLISHED}" in output
    assert "FAIL" not in output
    assert "RUN build" not in output


def test_a_pulled_image_that_reports_another_version_fails_naming_both(
    docker_project: Path, capsys
) -> None:
    runner = _clean_answers(version="3.4.4")

    result = build_docker_image.verify_image(
        PUBLISHED, "3.4.5", project_root=docker_project, docker="docker", runner=runner
    )

    assert result == 1
    assert len(runner.calls) == 3  # the size of an image that failed is not read
    assert "FAIL version (image reports '3.4.4', expected '3.4.5')" in capsys.readouterr().out


def test_the_verify_option_takes_its_version_from_the_option_or_a_plain_tag(
    docker_project: Path, monkeypatch, capsys
) -> None:
    monkeypatch.setattr(build_docker_image.shutil, "which", lambda _name: "/controlled/docker")
    keyword = {"project_root": docker_project}

    assert build_docker_image.main(["--verify", "ghcr.io/example/easyqc:3.4.5"], runner=_clean_answers(), **keyword) == 0
    assert build_docker_image.main(
        ["--verify", "ghcr.io/example/easyqc:3.4.5-abc1234", "--version", "3.4.5"],
        runner=_clean_answers(), **keyword,
    ) == 0
    capsys.readouterr()

    for image, option in (
        ("ghcr.io/example/easyqc:3.4.5-abc1234", []),        # the tag does not say the version
        ("ghcr.io/example/easyqc:latest", []),
        ("ghcr.io/example/easyqc", []),                      # no tag is named
        ("ghcr.io/example/easyqc", ["--version", "3.4.5"]),  # no tag is named
        ("ghcr.io/example/easyqc:3.4.5", ["--version", "three"]),
    ):
        runner = _ScriptedRunner()
        assert build_docker_image.main(["--verify", image, *option], runner=runner, **keyword) == 2
        assert runner.calls == []
    error = capsys.readouterr().err
    assert "ERROR docker image preflight:" in error
    assert "pass --version" in error
    assert "must name one tag" in error

    runner = _ScriptedRunner()  # the option without --verify names nothing to check
    assert build_docker_image.main(["--version", "3.4.5"], runner=runner, **keyword) == 2
    assert runner.calls == []
    assert "it goes with --verify" in capsys.readouterr().err


def test_verify_needs_the_check_script_and_the_licence_before_docker_runs(
    docker_project: Path, monkeypatch, capsys
) -> None:
    monkeypatch.setattr(build_docker_image.shutil, "which", lambda _name: "/controlled/docker")
    (docker_project / "packaging" / "docker" / "verify_image_contents.py").unlink()
    runner = _ScriptedRunner()

    assert build_docker_image.main(
        ["--verify", PUBLISHED], project_root=docker_project, runner=runner
    ) == 2

    assert runner.calls == []
    assert "missing build input: packaging/docker/verify_image_contents.py" in capsys.readouterr().err


# ---------------------------------------------------------------------------
# Preflight: refuse to start with an unsafe or unusable request
# ---------------------------------------------------------------------------
def test_main_requires_a_docker_executable_and_runs_nothing(
    docker_project: Path, monkeypatch, capsys
) -> None:
    monkeypatch.setattr(build_docker_image.shutil, "which", lambda _name: None)
    runner = _ScriptedRunner()

    result = build_docker_image.main(
        [], project_root=docker_project, runner=runner
    )

    assert result == 2
    assert runner.calls == []
    assert "docker" in capsys.readouterr().err.lower()


def test_missing_build_inputs_fail_preflight(
    docker_project: Path, capsys, tmp_path
) -> None:
    for name in (
        "packaging/docker/Dockerfile",
        ".dockerignore",
        "packaging/docker/verify_image_contents.py",
        "LICENSE",
    ):
        victim = docker_project / name
        saved = victim.read_bytes()
        victim.unlink()
        try:
            result = build_docker_image.build_image(
                project_root=docker_project, docker="docker", runner=_ScriptedRunner()
            )
        finally:
            victim.write_bytes(saved)
        assert result == 2, name
        assert name in capsys.readouterr().err


@pytest.mark.parametrize("kind", ["directory", "symlink"])
def test_license_that_is_not_a_regular_file_fails_preflight_before_docker_runs(
    docker_project: Path, capsys, kind: str
) -> None:
    licence = docker_project / "LICENSE"
    licence.unlink()
    if kind == "directory":
        licence.mkdir()
        (licence / "LICENSE").write_text(LICENSE_TEXT, encoding="utf-8")
    else:
        licence.symlink_to(docker_project / "requirements.txt")
    runner = _ScriptedRunner()

    result = build_docker_image.build_image(
        project_root=docker_project, docker="docker", runner=runner
    )

    assert result == 2
    assert runner.calls == []
    assert "LICENSE" in capsys.readouterr().err


@pytest.mark.parametrize(
    "dockerignore",
    [
        "",
        "projects/\n.git/\n.venv/\n",             # denylist: everything else leaks
        "**\n!easyqc.py\n!projects\n",           # re-includes real data
        "**\n!core/**\n!**/.env\n",              # re-includes a secret file
        "**\n!easyqc.py\n!tests\n!tests/**\n",    # re-includes non-runtime files
    ],
)
def test_context_that_is_not_the_runtime_allowlist_fails_preflight(
    docker_project: Path, capsys, dockerignore
) -> None:
    (docker_project / ".dockerignore").write_text(dockerignore, encoding="utf-8")

    result = build_docker_image.build_image(
        project_root=docker_project, docker="docker", runner=_ScriptedRunner()
    )

    assert result == 2
    assert ".dockerignore" in capsys.readouterr().err


@pytest.mark.parametrize(
    "version_source",
    [
        'EASYQC_VERSION = "3.4.5+local"\n',   # "+" is not a legal Docker tag byte
        "EASYQC_VERSION = read_version()\n",
        'EASYQC_VERSION = "3.4.5"\nEASYQC_VERSION = "3.4.6"\n',
        "",
    ],
)
def test_version_that_cannot_name_exactly_one_image_fails_preflight(
    docker_project: Path, capsys, version_source
) -> None:
    (docker_project / "easyqc.py").write_text(version_source, encoding="utf-8")

    result = build_docker_image.build_image(
        project_root=docker_project, docker="docker", runner=_ScriptedRunner()
    )

    assert result == 2
    assert "EASYQC_VERSION" in capsys.readouterr().err or "tag" in capsys.readouterr().err


@pytest.mark.parametrize(
    "version", ["1.2.0", "10.0.1-rc.1", "1.0.0_dev", "0.0.1"]
)
def test_image_tag_is_name_colon_version(version: str) -> None:
    assert build_docker_image.image_tag(version) == f"easyqc:{version}"


@pytest.mark.parametrize(
    "version", ["", "1.0.0+build7", ".bad", "1.0.0/x", "v1 v2", "1.0.0\nnext"]
)
def test_image_tag_rejects_values_docker_cannot_tag(version: str) -> None:
    with pytest.raises(build_docker_image.DockerImageBuildError):
        build_docker_image.image_tag(version)


@pytest.mark.parametrize("deny_all", ["**", "*"])
def test_allowlist_context_accepts_either_spelling_of_exclude_everything(
    deny_all: str,
) -> None:
    build_docker_image.require_allowlist_context(
        f"# comment\n\n{deny_all}\n!easyqc.py\n!core\n!core/**\n**/__pycache__\n"
    )


# ---------------------------------------------------------------------------
# The repository's own Dockerfile and .dockerignore honour both boundaries
# ---------------------------------------------------------------------------
def test_repository_dockerignore_reincludes_exactly_the_runtime_allowlist() -> None:
    text = DOCKERIGNORE.read_text(encoding="utf-8")

    build_docker_image.require_allowlist_context(text)

    reincluded = {
        line[1:].removesuffix("/**")
        for line in text.splitlines()
        if line.startswith("!")
    }
    assert reincluded == CONTEXT_ALLOWLIST
    assert build_docker_image.CONTEXT_ALLOWLIST == tuple(sorted(CONTEXT_ALLOWLIST))


def _dockerfile_copy_sources() -> list[str]:
    """Sources of every COPY that reads the build context (not another stage)."""

    sources: list[str] = []
    for raw_line in DOCKERFILE.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line.startswith("COPY ") or "--from=" in line:
            continue
        words = [word for word in line.split()[1:] if not word.startswith("--")]
        sources.extend(words[:-1])  # last word is the destination
    return sources


def test_repository_dockerfile_copies_only_allowlisted_paths_and_never_dot() -> None:
    sources = _dockerfile_copy_sources()

    assert sources, "Dockerfile must copy the runtime explicitly"
    for source in sources:
        assert source in CONTEXT_ALLOWLIST, source
    # Every allowlisted file must really arrive in the image.
    assert {"easyqc.py", "requirements.txt", "LICENSE"} <= set(sources)
    text = DOCKERFILE.read_text(encoding="utf-8")
    assert f"WORKDIR {build_docker_image.APP_ROOT}\n" in text
    # The application directory must arrive from the normalization stage.
    assert re.search(r"^COPY --from=\S+ \S+ " + re.escape(build_docker_image.APP_ROOT) + r"\s*$", text, re.MULTILINE)
    # Arguments after the image name belong to easyqc.py; that is how the
    # script asks it for --version.
    assert (
        f'ENTRYPOINT ["python", "{build_docker_image.APP_ROOT}/easyqc.py"]' in text
    )


_NORMALIZE = re.compile(r"<<'EASYQC_NORMALIZE'\n(.*?)\nEASYQC_NORMALIZE", re.DOTALL)


def test_dockerfile_normalization_removes_host_acls_and_fixes_modes(
    tmp_path: Path,
) -> None:
    """Run the Dockerfile's own normalization on files shaped like the tree.

    Every runtime file in the working tree carries a POSIX ACL (grants for the
    host users ubuntu and luochongjing) and most are 0600.  Measured on Docker
    28.1.1: BuildKit copies the ACL into the image and it overrides
    ``COPY --chmod``, so an unprivileged runtime user cannot read the entry.
    """

    match = _NORMALIZE.search(DOCKERFILE.read_text(encoding="utf-8"))
    assert match, "Dockerfile must normalize the copied application directory"

    root = tmp_path / "opt" / "easyqc"
    (root / "core").mkdir(parents=True)
    entry = root / "easyqc.py"
    entry.write_text("print('entry')\n", encoding="utf-8")
    entry.chmod(0o600)
    module = root / "core" / "a.py"
    module.write_text("", encoding="utf-8")
    module.chmod(0o600)
    (root / "core").chmod(0o700)
    try:
        acl = os.getxattr(EASYQC_ROOT / "easyqc.py", "system.posix_acl_access")
        for path in (entry, module, root / "core"):
            os.setxattr(path, "system.posix_acl_access", acl)
    except OSError as error:
        pytest.skip(f"ACL xattrs are not supported here: {error}")

    completed = subprocess.run(
        [sys.executable, "-", str(root)],
        input=match.group(1), capture_output=True, text=True, check=False,
    )

    assert completed.returncode == 0, completed.stderr
    assert stat.S_IMODE(entry.stat().st_mode) == 0o644
    assert stat.S_IMODE(module.stat().st_mode) == 0o644
    assert stat.S_IMODE((root / "core").stat().st_mode) == 0o755
    assert os.listxattr(entry) == []
    assert os.listxattr(root / "core") == []

_NOTICES = re.compile(r"<<'EASYQC_NOTICES'\n(.*?)\nEASYQC_NOTICES", re.DOTALL)


def _write_notices(site: Path, notices: Path) -> subprocess.CompletedProcess:
    """Run the Dockerfile's own notice script over a fake site-packages."""

    match = _NOTICES.search(DOCKERFILE.read_text(encoding="utf-8"))
    assert match, "Dockerfile must write a notice for every package it installs"
    notices.parent.mkdir(parents=True, exist_ok=True)  # WORKDIR /opt/easyqc
    return subprocess.run(
        [sys.executable, "-", str(notices), str(site)],
        input=match.group(1), capture_output=True, text=True, check=False,
    )


@pytest.mark.parametrize("directory", ["", "licenses/"])
def test_dockerfile_notices_carry_the_license_of_each_installed_package(
    tmp_path: Path, directory: str
) -> None:
    """Wheels keep their license files in .dist-info/ or, per PEP 639, in
    .dist-info/licenses/; measured in the real image, both layouts occur."""

    site = tmp_path / "site-packages"
    _write_distribution(
        site, "withfile", "1.0",
        "License-Expression: MIT\nLicense-File: LICENSE\nLicense-File: NOTICE\n",
        {directory + "LICENSE": "The withfile licence text\n",
         directory + "NOTICE": "The withfile notice\n"},
    )
    _write_distribution(site, "fieldonly", "2.0", "License: BSD 3-Clause License\n")
    _write_distribution(
        site, "fileonly", "4.0", "License-File: COPYING\n",
        {"COPYING": "The fileonly licence text\n"},
    )
    notices = tmp_path / "opt" / "easyqc" / NOTICES_DIR

    completed = _write_notices(site, notices)

    assert completed.returncode == 0, completed.stderr
    written = {path.name: path.read_text(encoding="utf-8") for path in notices.iterdir()}
    assert set(written) == {"withfile-1.0.txt", "fieldonly-2.0.txt", "fileonly-4.0.txt"}
    with_file = written["withfile-1.0.txt"]
    assert with_file.startswith("withfile 1.0\n")
    assert "License-Expression: MIT" in with_file
    assert "The withfile licence text" in with_file
    assert "The withfile notice" in with_file
    field_only = written["fieldonly-2.0.txt"]
    assert "fieldonly 2.0" in field_only
    assert "License: BSD 3-Clause License" in field_only
    assert "The fileonly licence text" in written["fileonly-4.0.txt"]


def test_dockerfile_notices_refuse_a_package_without_any_license_information(
    tmp_path: Path,
) -> None:
    site = tmp_path / "site-packages"
    _write_distribution(
        site, "withfile", "1.0", "License-Expression: MIT\n", {"LICENSE": "text\n"}
    )
    _write_distribution(site, "neither", "3.0", "")

    completed = _write_notices(site, tmp_path / "opt" / "easyqc" / NOTICES_DIR)

    assert completed.returncode != 0
    assert "neither 3.0" in completed.stderr


@pytest.mark.parametrize(
    "metadata",
    [
        "License-File: MISSING\n",
        "License-Expression: MIT\nLicense-File: MISSING\n",
    ],
)
def test_dockerfile_notices_refuse_a_license_file_the_package_does_not_ship(
    tmp_path: Path, metadata: str
) -> None:
    site = tmp_path / "site-packages"
    _write_distribution(site, "broken", "1.0", metadata)

    completed = _write_notices(site, tmp_path / "opt" / "easyqc" / NOTICES_DIR)

    assert completed.returncode != 0
    assert "broken 1.0" in completed.stderr
    assert "MISSING" in completed.stderr


def test_notices_written_by_the_dockerfile_satisfy_the_image_verifier(
    tmp_path: Path,
) -> None:
    """The build-time script and the in-image check must agree on file names."""

    verifier = _verifier()
    app_root = _runtime_tree(tmp_path / "opt" / "easyqc")
    shutil.rmtree(app_root / NOTICES_DIR)

    completed = _write_notices(_site_packages(app_root), app_root / NOTICES_DIR)

    assert completed.returncode == 0, completed.stderr
    assert _violations(verifier, app_root, tmp_path) == []
    (app_root / NOTICES_DIR / "beta-2.0.txt").unlink()
    assert len(_violations(verifier, app_root, tmp_path)) == 1


def test_repository_forbidden_paths_are_all_checked_and_none_is_allowlisted() -> None:
    verifier = _verifier()

    assert tuple(sorted(verifier.FORBIDDEN_NAMES)) == tuple(sorted(FORBIDDEN_NAMES))
    assert verifier.EXPECTED_ENTRIES == IMAGE_ENTRIES
    assert not CONTEXT_ALLOWLIST & set(FORBIDDEN_NAMES)


# ---------------------------------------------------------------------------
# docker/verify_image_contents.py: the check that runs inside the image
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("name", FORBIDDEN_NAMES)
def test_verifier_reports_each_forbidden_path_under_the_app_root(
    tmp_path: Path, name: str
) -> None:
    verifier = _verifier()
    app_root = _runtime_tree(tmp_path / "opt" / "easyqc")
    leaked = app_root / name
    if "." not in name or name.endswith(".json"):
        leaked.mkdir()
    else:
        leaked.write_text("SECRET\n", encoding="utf-8")

    violations = _violations(verifier, app_root, tmp_path)

    assert len(violations) == 1
    assert str(leaked) in violations[0]


def test_verifier_accepts_exactly_the_runtime_layout(tmp_path: Path, capsys, monkeypatch) -> None:
    verifier = _verifier()
    app_root = _runtime_tree(tmp_path / "opt" / "easyqc")
    monkeypatch.setattr(verifier, "SITE_PACKAGES", _site_packages(app_root))

    assert _violations(verifier, app_root, tmp_path) == []
    assert verifier.main([str(app_root), str(tmp_path), LICENSE_SHA256]) == 0
    output = capsys.readouterr().out
    for name in FORBIDDEN_NAMES:
        assert f"absent {app_root / name}" in output


@pytest.mark.parametrize("content", ["A different licence text\n", ""])
def test_verifier_reports_a_license_that_is_not_the_one_of_the_build_context(
    tmp_path: Path, content: str
) -> None:
    verifier = _verifier()
    app_root = _runtime_tree(tmp_path / "opt" / "easyqc")
    (app_root / "LICENSE").write_text(content, encoding="utf-8")

    violations = _violations(verifier, app_root, tmp_path)

    assert len(violations) == 1
    assert str(app_root / "LICENSE") in violations[0]


def test_verifier_refuses_to_run_without_the_digest_of_the_build_context_license(
    tmp_path: Path, capsys
) -> None:
    """Without the digest nothing could tell a replaced LICENSE from the real one."""

    verifier = _verifier()
    app_root = _runtime_tree(tmp_path / "opt" / "easyqc")
    with pytest.raises(TypeError):
        verifier.find_violations(app_root, scan_root=tmp_path)

    assert verifier.main([str(app_root), str(tmp_path)]) == 2
    assert "usage" in capsys.readouterr().err


@pytest.mark.parametrize("layout", ["missing", "empty"])
def test_verifier_requires_a_non_empty_notice_directory(
    tmp_path: Path, layout: str
) -> None:
    verifier = _verifier()
    app_root = _runtime_tree(tmp_path / "opt" / "easyqc")
    notices = app_root / NOTICES_DIR
    if layout == "empty":
        for path in notices.iterdir():
            path.unlink()
    else:
        shutil.rmtree(notices)

    violations = _violations(verifier, app_root, tmp_path)

    assert len(violations) == 1
    assert str(notices) in violations[0]


def test_verifier_reports_an_installed_package_without_a_notice_file(
    tmp_path: Path,
) -> None:
    verifier = _verifier()
    app_root = _runtime_tree(tmp_path / "opt" / "easyqc")
    _write_distribution(_site_packages(app_root), "gamma", "3.0", "License: MIT\n")

    violations = _violations(verifier, app_root, tmp_path)

    assert len(violations) == 1
    assert str(app_root / NOTICES_DIR / "gamma-3.0.txt") in violations[0]


@pytest.mark.parametrize(
    "extra", ["packaging", "tests", "build.py", "Dockerfile", "core/__pycache__/a.cpython-310.pyc", "core/.pytest_cache"]
)
def test_verifier_rejects_anything_beyond_the_runtime_layout(
    tmp_path: Path, extra: str
) -> None:
    verifier = _verifier()
    app_root = _runtime_tree(tmp_path / "opt" / "easyqc")
    path = app_root / extra
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("", encoding="utf-8")

    violations = _violations(verifier, app_root, tmp_path)

    assert violations
    assert any(str(path) in line or str(path.parent) in line for line in violations)


@pytest.mark.parametrize("name", ["projects.json", "app_settings.json", "custom_functions.json", "Claude outputs"])
def test_verifier_finds_easyqc_state_files_anywhere_in_the_filesystem(
    tmp_path: Path, name: str
) -> None:
    verifier = _verifier()
    app_root = _runtime_tree(tmp_path / "opt" / "easyqc")
    leaked = tmp_path / "elsewhere" / "copy" / name
    leaked.parent.mkdir(parents=True)
    leaked.write_text("SECRET\n", encoding="utf-8")

    violations = _violations(verifier, app_root, tmp_path)

    assert violations == [verifier.leak_message(str(leaked))]


def test_verifier_ignores_generic_names_outside_the_app_root_and_pseudo_filesystems(
    tmp_path: Path,
) -> None:
    verifier = _verifier()
    app_root = _runtime_tree(tmp_path / "opt" / "easyqc")
    # Measured in the real base image: numpy ships .../f2py/tests/src/modules.
    (tmp_path / "usr" / "lib" / "numpy" / "f2py" / "modules").mkdir(parents=True)
    (tmp_path / "usr" / "share" / "raw").mkdir(parents=True)
    (tmp_path / "proc" / "projects.json").parent.mkdir(parents=True)
    (tmp_path / "proc" / "projects.json").write_text("", encoding="utf-8")

    assert _violations(verifier, app_root, tmp_path) == []


def test_verifier_reports_a_directory_it_cannot_read(tmp_path: Path) -> None:
    """os.walk skips unreadable directories silently; that must not pass as clean."""

    if os.geteuid() == 0:
        pytest.skip("root reads every directory, so nothing can be hidden from it")
    verifier = _verifier()
    app_root = _runtime_tree(tmp_path / "opt" / "easyqc")
    sealed = tmp_path / "root-only"
    sealed.mkdir()
    (sealed / "projects.json").write_text("SECRET\n", encoding="utf-8")
    sealed.chmod(0o000)
    try:
        violations = _violations(verifier, app_root, tmp_path)
    finally:
        sealed.chmod(0o700)

    assert len(violations) == 1
    assert str(sealed) in violations[0]


def test_verifier_refuses_a_missing_app_root_and_exits_nonzero(
    tmp_path: Path, capsys
) -> None:
    verifier = _verifier()

    assert verifier.main([str(tmp_path / "absent"), str(tmp_path), LICENSE_SHA256]) == 1
    assert "absent" in capsys.readouterr().out


# ---------------------------------------------------------------------------
# build.py: the option delegates, and never mixes with PyInstaller inputs
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("code", [0, 1, 2])
def test_build_entry_delegates_the_docker_option_to_the_script(
    monkeypatch, code: int
) -> None:
    calls: list[list[str] | None] = []
    monkeypatch.setattr(
        build_docker_image, "main", lambda argv=None: calls.append(argv) or code
    )

    with pytest.raises(SystemExit) as stop:
        build_script.main(["--docker-image"])

    assert stop.value.code == code
    # The script gets its own empty argv: it must not re-parse build.py's.
    assert calls == [[]]


def test_real_build_entry_reaches_the_docker_script_without_docker_installed(
    tmp_path: Path,
) -> None:
    """End to end through build.py: the delegation must not trip over argv."""

    environment = {**os.environ, "PATH": str(tmp_path)}

    completed = subprocess.run(
        [sys.executable, str(EASYQC_ROOT / "packaging" / "build.py"), "--docker-image"],
        cwd=EASYQC_ROOT, env=environment, capture_output=True, text=True, check=False,
    )

    # Preflight of the script, not argparse of build.py or of the script.
    assert completed.returncode == 2
    assert "docker executable not found on PATH" in completed.stderr
    assert "unrecognized arguments" not in completed.stderr
    assert "PyInstaller" not in completed.stdout


@pytest.mark.parametrize(
    "arguments",
    [
        ["--docker-image", "--clean"],
        ["--docker-image", "--skip-smoke"],
        ["--docker-image", "--linux-cursor-deb", "cursor.deb"],
        ["--docker-image", "--version", "9.9.9"],
        [
            "--docker-image", "--release-input", "input.json",
            "--release-input-sha256", "abc", "--packet-root", "packet",
        ],
    ],
)
def test_docker_option_rejects_pyinstaller_and_release_inputs(
    monkeypatch, capsys, arguments: list[str]
) -> None:
    calls: list[list[str] | None] = []
    monkeypatch.setattr(
        build_docker_image, "main", lambda argv=None: calls.append(argv) or 0
    )

    with pytest.raises(SystemExit) as stop:
        build_script.main(arguments)

    assert stop.value.code == 1
    assert calls == []
    # build.py's error() prints to stdout (see its error() helper).
    assert "--docker-image" in capsys.readouterr().out


def test_build_help_advertises_the_docker_option(capsys) -> None:
    with pytest.raises(SystemExit) as stop:
        build_script.main(["--help"])

    assert stop.value.code == 0
    assert "--docker-image" in capsys.readouterr().out


def test_pyinstaller_entry_is_unchanged_when_the_docker_option_is_absent(
    monkeypatch, capsys
) -> None:
    calls: list[list[str] | None] = []
    monkeypatch.setattr(
        build_docker_image, "main", lambda argv=None: calls.append(argv) or 0
    )
    monkeypatch.setattr(build_script, "SYSTEM", "Linux")
    # The environment checks are host-specific (PyInstaller may be absent);
    # the contract under test is which build path runs, so start after them.
    for check in ("check_python", "check_pyinstaller", "check_deps"):
        monkeypatch.setattr(build_script, check, lambda *args, **kwargs: None)

    with pytest.raises(SystemExit) as stop:
        build_script.main([])

    assert stop.value.code == 1
    assert calls == []
    # build.py's error() prints to stdout (see its error() helper).
    assert "--linux-cursor-deb" in capsys.readouterr().out


# ---------------------------------------------------------------------------
# Real Docker: what the daemon actually receives from this repository
# ---------------------------------------------------------------------------
def _docker(command: list[str], **kwargs) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["docker", *command], check=True, capture_output=True, text=True, **kwargs
    )


@pytest.mark.skipif(shutil.which("docker") is None, reason="docker unavailable")
def test_real_build_context_contains_only_the_runtime_allowlist() -> None:
    tag = f"easyqc-context-test:{time.time_ns()}"
    container = ""
    try:
        _docker(
            ["build", "--quiet", "--file", "-", "--tag", tag, "."],
            input="FROM scratch\nCOPY . /ctx\n",
            cwd=EASYQC_ROOT,
        )
        container = _docker(["create", tag, "/none"]).stdout.strip()
        with subprocess.Popen(
            ["docker", "export", container], stdout=subprocess.PIPE
        ) as export:
            with tarfile.open(fileobj=export.stdout, mode="r|") as archive:
                members = [member.name for member in archive]
            export.wait()
        assert export.returncode == 0
    finally:
        if container:
            subprocess.run(["docker", "rm", "--force", container], capture_output=True)
        subprocess.run(["docker", "rmi", "--force", tag], capture_output=True)

    context = sorted(name for name in members if name.startswith("ctx/"))
    top_level = {name.split("/")[1] for name in context}
    assert top_level == (CONTEXT_ALLOWLIST - {"docs/manual"}) | {"docs"}
    assert {name.split("/")[2] for name in context if name.startswith("ctx/docs/")} <= {"", "manual"}
    components = {part for name in context for part in name.split("/")}
    assert not components & set(FORBIDDEN_NAMES)
    assert "__pycache__" not in components
    assert not any(name.endswith(".pyc") for name in context)
    assert "ctx/easyqc.py" in context
    assert "ctx/requirements.txt" in context
    assert "ctx/LICENSE" in context
