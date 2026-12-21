from __future__ import annotations

from pathlib import Path
import re


def test_native_installer_workflow_has_exact_three_platform_release_matrix() -> None:
    root = Path(__file__).resolve().parents[2]
    workflow = root / ".github" / "workflows" / "native-installers.yml"

    text = workflow.read_text(encoding="utf-8")

    assert "workflow_dispatch:" in text
    assert "tags:" in text
    assert "ubuntu-22.04" in text
    assert "windows-2022" in text
    assert "macos-15" in text
    assert "linux-x86_64" in text
    assert "windows-x86_64" in text
    assert "macos-arm64" in text
    assert "uv pip sync --require-hashes" in text
    assert "scripts/build_native_installer.py" in text
    assert "read_product_version" in text
    assert "artifact-manifest.json" in text
    assert "SHA256SUMS" in text
    assert "continue-on-error" not in text

    uses = re.findall(r"^\s*-?\s*uses:\s*([^\s]+)\s*$", text, flags=re.MULTILINE)
    assert uses
    for action in uses:
        assert re.search(r"@[0-9a-f]{40}$", action), action


def test_native_installer_workflow_does_not_claim_signing_without_secrets() -> None:
    root = Path(__file__).resolve().parents[2]
    text = (
        root / ".github" / "workflows" / "native-installers.yml"
    ).read_text(encoding="utf-8")

    assert "codesign" not in text
    assert "notarytool" not in text
    assert "signtool" not in text
    assert "signed: false" in text


def _workflow_text() -> str:
    root = Path(__file__).resolve().parents[2]
    return (root / ".github" / "workflows" / "native-installers.yml").read_text(
        encoding="utf-8"
    )


def _step(text: str, name: str) -> str:
    """The body of one step, from its name up to the next step."""
    return text.split(f"name: {name}", 1)[1].split("\n      - name:", 1)[0]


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
    that fails for a reason worth knowing keeps its output, and on failure writes
    the lines that say why to annotations and still fails with the command's own
    exit code."""
    text = _workflow_text()

    for name in (
        "Run packaging contract tests",
        "Freeze Linux application",
        "Freeze Windows or macOS application",
        "Build native installer and integrity metadata",
        "Validate package integrity metadata",
        "Install, launch and uninstall Debian package",
        "Mount and inspect macOS disk image",
    ):
        step = _step(text, name)
        assert 'tee "$RUNNER_TEMP/' in step, name
        assert 'status="${PIPESTATUS[0]}"' in step, name
        assert "::error" in step, name
        assert 'exit "$status"' in step, name

    # The Windows step is PowerShell, and publishing is the only step with write
    # access: both write why they failed to annotations and still fail.
    windows = _step(text, "Install, launch and uninstall Windows setup")
    handler = windows.split("catch {", 1)[1]
    assert "::error title=Windows setup failed::" in handler
    assert re.search(r"^\s*throw\s*$", handler, flags=re.MULTILINE), "the handler must rethrow"
    publishing = text.rsplit("name: Attach the installers to the release", 1)[1]
    assert 'tee "$RUNNER_TEMP/' in publishing
    assert "::error" in publishing
    assert 'exit "$status"' in publishing


def test_native_installer_workflow_attaches_the_installers_to_the_release_of_a_tag() -> None:
    """The manual sends users to the Releases page for installers, and run artifacts
    expire.  Once every platform has built, the installers are attached to the
    release of the tag that was pushed: only then, and in a job of its own, so the
    build jobs keep read-only access."""
    text = _workflow_text()

    assert "  publish:" in text
    build, publish = text.split("  build:", 1)[1].split("  publish:", 1)

    assert "needs: build" in publish
    assert "github.event_name == 'push' && startsWith(github.ref, 'refs/tags/v')" in publish
    assert "contents: write" in publish
    assert "contents: write" not in build
    assert "GH_TOKEN: ${{ github.token }}" in publish
    assert "scripts/publish_release_assets.py" in publish
    downloads = re.findall(r"uses:\s*(actions/download-artifact@\S+)", publish)
    assert downloads, "the publish job must download what the build jobs uploaded"
    for action in downloads:
        assert re.search(r"@[0-9a-f]{40}$", action), action
