"""The installer workflow, read as text: what it must always do and never do.

It is the only way the program reaches people who cannot build it, and it can
only be tried on GitHub.  These tests are the contract between the workflow
and the scripts it runs — packaging/build_native_installer.py,
packaging/build_portable_archive.py and packaging/publish_release_assets.py —
and the same tests run first in every build job.
"""

from __future__ import annotations

from pathlib import Path
import re

import publish_release_assets as publisher


def _workflow_text() -> str:
    root = Path(__file__).resolve().parents[2]
    return (root / ".github" / "workflows" / "native-installers.yml").read_text(
        encoding="utf-8"
    )


def _step(text: str, name: str) -> str:
    """The body of one step, from its name up to the next step."""
    return text.split(f"name: {name}", 1)[1].split("\n      - name:", 1)[0]


def _condition(text: str, name: str) -> str:
    """The ``if:`` line of one step, or an empty string when it has none."""
    header = _step(text, name).split("shell:", 1)[0]
    found = re.search(r"^\s*if:(.*)$", header, flags=re.MULTILINE)
    return found.group(1).strip() if found else ""


def test_the_build_matrix_has_one_row_per_product_with_its_runner_and_lock() -> None:
    text = _workflow_text()

    assert "workflow_dispatch:" in text
    assert "tags:" in text
    for fragment in (
        "key: linux-x86_64-ubuntu-22.04",
        "runner: ubuntu-22.04",
        "variant: ubuntu-22.04",
        "lock: packaging/locks/python-3.10.17/linux-x86_64/build.txt",
        "key: linux-x86_64-ubuntu-24.04",
        "runner: ubuntu-24.04",
        "variant: ubuntu-24.04",
        "key: windows-x86_64",
        "runner: windows-2022",
        "lock: packaging/locks/python-3.10.17/windows-x86_64/build.txt",
        "key: macos-arm64",
        "runner: macos-15",
        "lock: packaging/locks/python-3.10.17/macos-arm64/build.txt",
        "key: macos-x86_64",
        "runner: macos-15-intel",
        "lock: packaging/locks/python-3.10.17/macos-x86_64/build.txt",
        "uv pip sync --require-hashes",
        "packaging/build_native_installer.py",
        "packaging/build_portable_archive.py",
        "packaging/publish_release_assets.py",
        "read_product_version",
        "artifact-manifest.json",
        "SHA256SUMS",
    ):
        assert fragment in text, fragment
    assert "continue-on-error" not in text

    uses = re.findall(r"^\s*-?\s*uses:\s*([^\s]+)\s*$", text, flags=re.MULTILINE)
    assert uses
    for action in uses:
        assert re.search(r"@[0-9a-f]{40}$", action), action


def test_the_version_comes_from_easyqc_py_unless_one_is_typed() -> None:
    """The version used to be typed by hand, with 1.0.0 as the default; the source
    has said 1.4.0 for a long time.  It is the source's unless the caller insists,
    and then it has to agree with the source."""

    text = _workflow_text()
    inputs = text.split("workflow_dispatch:", 1)[1].split("push:", 1)[0]

    assert re.search(r"version:\s*\n\s*description:[^\n]*\n\s*required: false", inputs)
    resolve = _step(text, "Resolve and validate release version")
    assert "read_product_version" in resolve
    assert 'requested=os.environ["VERSION"].strip()' in resolve
    assert "does not match source" in resolve


def test_native_installer_workflow_does_not_claim_signing_without_secrets() -> None:
    """No step signs anything — that needs credentials nobody has configured — and the
    manifest says so.  Checking a signature that is already there, as the macOS
    archive check does, is not signing."""

    text = _workflow_text()

    assert "notarytool" not in text
    assert "signtool" not in text
    for command in re.findall(r"codesign[^\n&|]*", text):
        assert not re.search(r"(--sign\b|\s-s\s)", command), command
    assert "signed: false" in text


def test_native_installer_workflow_installs_every_qt_xcb_library_the_runner_lacks() -> None:
    """build.py refuses to freeze while ``ldd`` on libqxcb.so names a system library it
    cannot find.  On Ubuntu 22.04 the Qt packages named here bring, with their
    dependencies, 34 of the 42 packages that provide those libraries; the rest came
    from whatever the runner image happened to carry, and the freeze step ended
    within a second on every run.  They are named here now."""
    install_step = _step(_workflow_text(), "Install Linux packaging and Qt libraries")

    for package in (
        "libegl1", "libgl1", "libxkbcommon-x11-0", "libxcb-icccm4",
        "libxcb-keysyms1", "libxcb-render-util0", "libxcb-xinerama0", "xvfb",
        "libdbus-1-3", "libfontconfig1", "libglib2.0-0", "libpcre3",
        "libxcb-image0", "libxcb-shape0", "libxcb-util1", "zlib1g",
    ):
        pattern = rf"(?<![A-Za-z0-9.+-]){re.escape(package)}(?![A-Za-z0-9.+-])"
        assert re.search(pattern, install_step), package


def test_native_installer_workflow_reports_failures_in_annotations() -> None:
    """Job logs can only be read by a signed-in reader with admin rights; the
    annotations of a public repository can be read through the API.  Each step
    that fails for a reason worth knowing keeps its output, and on failure hands
    the lines that say why to scripts/ci_annotations.py and still fails with the
    command's own exit code."""
    text = _workflow_text()

    for name in (
        "Run packaging contract tests",
        "Freeze Linux application",
        "Freeze Windows or macOS application",
        "Build native installer and integrity metadata",
        "Validate package integrity metadata",
        "Install, launch and uninstall Debian package",
        "Mount and inspect macOS disk image",
        "Build portable archive",
        "Verify portable archive on Linux",
        "Verify portable archive on macOS",
    ):
        step = _step(text, name)
        assert 'tee "$RUNNER_TEMP/' in step, name
        assert 'status="${PIPESTATUS[0]}"' in step, name
        assert "scripts/ci_annotations.py" in step, name
        assert 'exit "$status"' in step, name

    # The Windows steps are PowerShell, and publishing is the only step with write
    # access: each reports why it failed and still fails.
    for name, title in (
        ("Install, launch and uninstall Windows setup", "Windows setup failed"),
        ("Verify portable archive on Windows", "Portable archive check failed"),
    ):
        handler = _step(text, name).split("catch {", 1)[1]
        assert "scripts/ci_annotations.py" in handler
        assert title in handler
        assert "--line" in handler
        assert re.search(r"^\s*throw\s*$", handler, flags=re.MULTILINE), "the handler must rethrow"
    # The packaged program has no console (easyqc.spec: console=False).  Called
    # with & it is not waited for and $LASTEXITCODE stays unset — run 11 failed
    # on an empty exit code — so every launch check starts it with Start-Process,
    # waits and reads ExitCode; its output is redirected to a file so that the
    # program has a stdout to print --help to.
    for name in ("Install, launch and uninstall Windows setup", "Verify portable archive on Windows"):
        step = _step(text, name)
        assert (
            "Start-Process -FilePath $app -ArgumentList '--help' -Wait -PassThru"
            in step
        ), name
        assert "-RedirectStandardOutput" in step, name
        assert "if ($LASTEXITCODE" not in step, name
    publishing = text.rsplit("name: Attach the installers to the release", 1)[1]
    assert 'tee "$RUNNER_TEMP/' in publishing
    assert "scripts/ci_annotations.py" in publishing
    assert 'exit "$status"' in publishing


def test_native_installer_workflow_never_writes_one_annotation_per_line() -> None:
    """A step shows ten error annotations and drops the rest: runs 8 and 9 showed
    the first ten of the fifteen lines the contract-test step wrote, one per
    failed test.  No step writes ``::error`` itself any more; the lines go
    through scripts/ci_annotations.py, which packs them and is tested where
    the contract tests run."""
    text = _workflow_text()

    assert "::error" not in text
    assert "tests/test_scripts/test_ci_annotations.py" in text


def test_the_scripts_that_build_and_publish_are_tested_in_every_build_job() -> None:
    """The portable archive and the publisher run on every platform; their tests
    run before anything is frozen, on that same platform."""
    step = _step(_workflow_text(), "Run packaging contract tests")

    for path in (
        "tests/test_scripts/test_native_installer_build.py",
        "tests/test_scripts/test_native_installer_workflow.py",
        "tests/test_scripts/test_build_portable_archive.py",
        "tests/test_scripts/test_publish_release_assets.py",
        "tests/test_packaging_tools",
    ):
        assert path in step, path


def test_native_installer_workflow_mounts_the_disk_image_with_single_dash_options() -> None:
    """``hdiutil attach`` takes single-dash options: ``--mountpoint`` ended run 9
    with "unknown option" before the image was ever mounted."""

    step = _step(_workflow_text(), "Mount and inspect macOS disk image")
    commands = "\n".join(
        line for line in step.splitlines() if not line.lstrip().startswith("#")
    )

    assert "hdiutil attach -readonly -nobrowse \\" in commands
    assert '-mountpoint "$mountpoint"' in commands
    assert "--mountpoint" not in commands


def test_every_row_builds_an_archive_and_starts_a_copy_of_it() -> None:
    """The archive is what people without administrator rights download.  Every row
    builds one straight from the frozen tree, then proves that a copy of it runs
    from somewhere else: a new folder whose path has a space and characters
    outside ASCII, read-only on Linux, because the program must not write into
    its own folder."""
    text = _workflow_text()

    assert _condition(text, "Build portable archive") == ""
    build = _step(text, "Build portable archive")
    assert "packaging/build_portable_archive.py" in build
    assert '--output-dir "dist/native/${{ matrix.key }}/portable"' in build
    assert '--source-revision "$GITHUB_SHA"' in build

    linux = _step(text, "Verify portable archive on Linux")
    assert _condition(text, "Verify portable archive on Linux") == "runner.os == 'Linux'"
    assert "解压 检查" in linux
    assert "unzip -q" in linux and "S_ISLNK" in linux
    assert "chmod -R a-w" in linux
    assert '"$where/EasyQC/EasyQC" --help' in linux

    macos = _step(text, "Verify portable archive on macOS")
    assert _condition(text, "Verify portable archive on macOS") == "runner.os == 'macOS'"
    assert "ditto -x -k" in macos
    assert "codesign --verify --deep --strict" in macos
    assert "unzip -q" in macos

    windows = _step(text, "Verify portable archive on Windows")
    assert _condition(text, "Verify portable archive on Windows") == "runner.os == 'Windows'"
    assert "Expand-Archive" in windows
    assert "解压 检查" in windows


def test_only_rows_with_an_installer_build_and_try_one() -> None:
    text = _workflow_text()

    for name in (
        "Build native installer and integrity metadata",
        "Validate package integrity metadata",
    ):
        assert _condition(text, name) == "${{ matrix.installer }}", name
    for name, system in (
        ("Install, launch and uninstall Debian package", "Linux"),
        ("Install, launch and uninstall Windows setup", "Windows"),
        ("Mount and inspect macOS disk image", "macOS"),
    ):
        assert _condition(text, name) == f"runner.os == '{system}' && matrix.installer", name


def test_run_artifacts_are_found_again_after_failed_jobs_are_rerun() -> None:
    """Run 15 could not publish on its fourth attempt: the artifacts were named
    with the attempt, so after only the macOS job had been rerun the publish job
    looked for attempt 4 and found neither Linux nor Windows.  A name holds the
    run only; a rerun replaces its own row's artifact."""

    text = _workflow_text()
    upload = text.rsplit("uses: actions/upload-artifact@", 1)[1]

    assert "name: EasyQC-${{ steps.release.outputs.version }}-${{ matrix.key }}-${{ github.run_id }}" in upload
    assert "overwrite: true" in upload
    assert "github.run_attempt" not in text


def test_every_run_publishes_what_the_rows_built_to_a_release() -> None:
    """Run artifacts expire and need a login; the manual sends users to the Releases
    page.  Once every row has built and passed, the publish job attaches exactly
    what the publisher expects: to the release of a pushed tag, or — for a manual
    run — to latest-build.  Only that job can write."""
    text = _workflow_text()

    assert "  publish:" in text
    build, publish = text.split("  build:", 1)[1].split("  publish:", 1)

    assert "needs: build" in publish
    assert "\n    if:" not in publish.split("steps:", 1)[0], "a manual run publishes too"
    assert "contents: write" in publish
    assert "contents: write" not in build
    assert "GH_TOKEN: ${{ github.token }}" in publish
    assert "packaging/publish_release_assets.py" in publish
    assert "github.ref_type == 'tag' && github.ref_name || 'latest-build'" in publish
    assert '--tag "$RELEASE_TAG" --commit "$GITHUB_SHA" --directory release' in publish
    downloaded = re.findall(r"pattern: EasyQC-\*-(\S+)-\$\{\{ github\.run_id \}\}", publish)
    assert downloaded == [row.key for row in publisher.ROWS]
    for action in re.findall(r"uses:\s*(actions/download-artifact@\S+)", publish):
        assert re.search(r"@[0-9a-f]{40}$", action), action

def test_the_intel_mac_lock_is_the_macos_lock() -> None:
    """The macOS build lock lists the hashes of every platform's wheels — the PySide6
    macOS wheel is one universal file for both chips — so the Intel row builds from
    the same lock as the Apple silicon row.  The file is a copy, kept identical here
    so that the two cannot be changed one without the other; uv resolved every
    package of it for x86_64-apple-darwin with --require-hashes on 2026-12-23."""
    root = Path(__file__).resolve().parents[2]
    locks = root / "packaging" / "locks" / "python-3.10.17"
    intel = (locks / "macos-x86_64" / "build.txt").read_text(encoding="utf-8")

    assert intel == (locks / "macos-arm64" / "build.txt").read_text(encoding="utf-8")
    assert intel.startswith("--index-url https://pypi.org/simple\n--only-binary :all:\n")
    assert "--hash=sha256:" in intel


def test_the_row_that_the_publisher_expects_builds_the_test_kit() -> None:
    text = _workflow_text()
    name = "Build the test kit"

    assert _condition(text, name) == f"${{{{ matrix.key == '{publisher.KIT_ROW}' }}}}"
    step = _step(text, name)
    assert "python release_test/build_kit.py" in step
    # Below the folder that is uploaded as the run artifact of the row.
    assert '--output-dir "dist/native/${{ matrix.key }}/kit"' in step
    assert text.index(f"name: {name}") < text.index("actions/upload-artifact")
