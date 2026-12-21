from __future__ import annotations

from collections.abc import Callable
import errno
import hashlib
import json
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import sys

import pytest

import core.managed_runtime_launcher as launcher_module
from core.managed_runtime import (
    ManagedRuntimeError,
    MaterializationRequest,
    MaterializationResult,
    verify_artifact_set,
)
from core.managed_runtime_launcher import (
    install_stable_launchers,
    inspect_stable_launchers,
    next_windows_path,
    render_launcher_artifacts,
    without_windows_path,
)
from core.managed_runtime_platform import (
    HostPreflightSnapshot,
    ManagedRuntimePaths,
    resolve_runtime_paths,
)
from core.managed_runtime_transaction import (
    RuntimeSmokeCommandResult,
    RuntimeTransactionController,
    RuntimeTransactionRequest,
)
from models.managed_runtime import ReleaseManifestV1, RuntimeTargetV1


MIB = 1024 * 1024
SOURCE_REVISION = "a" * 40
POSIX_INTEGRATION = pytest.mark.skipif(
    sys.platform == "win32",
    reason="stable POSIX launcher integration requires POSIX scripts and symlinks",
)


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _native_posix_target() -> RuntimeTargetV1:
    if sys.platform == "darwin":
        return RuntimeTargetV1("macos", "13", "arm64")
    if sys.platform.startswith("linux"):
        return RuntimeTargetV1("linux", "22.04", "x86_64")
    raise RuntimeError("POSIX launcher fixture requires Linux or macOS")


def _manifest(payload: Path, version: str = "1.0.0") -> ReleaseManifestV1:
    payload.mkdir(parents=True)
    target = _native_posix_target()
    files = {
        "uv": b"uv",
        "python.tar.gz": b"python",
        "easyqc-source.tar.gz": b"source",
        "requirements.lock": b"lock",
        "dependency.whl": b"wheel",
    }
    for name, data in files.items():
        (payload / name).write_bytes(data)

    def artifact(kind: str, filename: str) -> dict[str, object]:
        data = files[filename]
        return {
            "kind": kind,
            "filename": filename,
            "size_bytes": len(data),
            "sha256": _sha256(data),
        }

    manifest = ReleaseManifestV1.from_json_object(
        {
            "schema_version": 1,
            "release_id": f"easyqc-{version}-stable-{target.os}",
            "channel": "stable",
            "target": target.to_json_object(),
            "easyqc": {
                "version": version,
                "source_filename": "easyqc-source.tar.gz",
                "source_sha256": _sha256(files["easyqc-source.tar.gz"]),
                "entrypoint": "easyqc.py",
            },
            "uv": {
                "version": "0.11.29",
                "filename": "uv",
                "size_bytes": len(files["uv"]),
                "sha256": _sha256(files["uv"]),
            },
            "python": {
                "version": "3.13.13",
                "build": "20260720",
                "key": (
                    "cpython-3.13.13-darwin-aarch64-none"
                    if target.os == "macos"
                    else "cpython-3.13.13-linux-x86_64-gnu"
                ),
                "filename": "python.tar.gz",
                "size_bytes": len(files["python.tar.gz"]),
                "sha256": _sha256(files["python.tar.gz"]),
            },
            "lock": {
                "filename": "requirements.lock",
                "sha256": _sha256(files["requirements.lock"]),
                "require_hashes": True,
            },
            "artifacts": [
                artifact("easyqc-source", "easyqc-source.tar.gz"),
                artifact("lock", "requirements.lock"),
                artifact("wheel", "dependency.whl"),
            ],
            "sources": [],
            "notices": [],
            "expanded_version_bytes": 4096,
            "required_free_bytes": 256 * MIB + 4096,
            "smoke_contract_version": 1,
        }
    )
    (payload / "release-manifest.json").write_bytes(manifest.canonical_bytes)
    return manifest


def _passing_snapshot(target: RuntimeTargetV1) -> HostPreflightSnapshot:
    if target.os == "macos":
        return HostPreflightSnapshot(
            os_name="macos",
            os_version="13",
            distribution_id=None,
            arch="arm64",
            available_free_bytes=2 * 1024 * MIB,
            root_writable=True,
            privileged=False,
            root_is_safe=True,
            available_native_libraries=(),
        )
    return HostPreflightSnapshot(
        os_name="linux",
        os_version="22.04",
        distribution_id="ubuntu",
        arch="x86_64",
        available_free_bytes=2 * 1024 * MIB,
        root_writable=True,
        privileged=False,
        root_is_safe=True,
        available_native_libraries=("libxcb-cursor.so.0",),
    )


class StableFakeAdapter:
    def materialize(self, request: MaterializationRequest) -> MaterializationResult:
        # A copied interpreter binary cannot relocate its standard library on
        # uv-managed standalone CPython (build prefix is absent), which fails
        # with "No module named 'encodings'" on CI runners. The shell wrapper
        # keeps the executable inside the version root and execs the real
        # interpreter with argv preserved.
        runtime_python = request.version_root / "runtime" / "python"
        runtime_python.parent.mkdir()
        native_python = shlex.quote(str(Path(sys.executable).resolve()))
        runtime_python.write_text(
            f'#!/bin/sh\nexec {native_python} "$@"\n',
            encoding="utf-8",
        )
        runtime_python.chmod(0o755)
        environment_python = request.version_root / "env" / "bin" / "python"
        environment_python.parent.mkdir(parents=True)
        environment_python.symlink_to(runtime_python)
        app = request.version_root / "app"
        app.mkdir()
        entrypoint = app / "easyqc.py"
        entrypoint.write_text(
            "import json, sys\n"
            f"VERSION = {request.manifest.easyqc.version!r}\n"
            "if '--exit-23' in sys.argv:\n"
            "    raise SystemExit(23)\n"
            "if '--version' in sys.argv:\n"
            "    print(VERSION)\n"
            "else:\n"
            "    print(json.dumps(sys.argv[1:], ensure_ascii=False))\n",
            encoding="utf-8",
        )
        (app / "easyqc_install.py").write_text(
            "import json, sys\n"
            "print('INSTALLER ' + json.dumps(sys.argv[1:], ensure_ascii=False))\n",
            encoding="utf-8",
        )
        return MaterializationResult(environment_python, entrypoint)


class PassingSmoke:
    def run(
        self,
        python_executable: Path,
        entrypoint: Path,
        expected_version: str,
        timeout_seconds: float,
    ) -> tuple[RuntimeSmokeCommandResult, ...]:
        return (
            RuntimeSmokeCommandResult(
                "version",
                (str(python_executable), str(entrypoint), "--version"),
                0,
                f"{expected_version}\n",
                "",
            ),
            RuntimeSmokeCommandResult(
                "qt-offscreen",
                (str(python_executable), "-c", "<fixed-qt-smoke>"),
                0,
                "QT_OFFSCREEN_OK 6.11.1\n",
                "",
            ),
        )


def _installed_runtime(tmp_path: Path):
    root = tmp_path / "测试 root's folder"
    exposure = tmp_path / "用户 bin"
    payload = tmp_path / "payload"
    manifest = _manifest(payload)
    paths = resolve_runtime_paths(
        manifest.target,
        "user",
        user_data_root=str(root),
    )
    launchers = install_stable_launchers(
        paths,
        posix_exposure_root=exposure,
        environment_path=f"/usr/bin:{exposure}",
    )
    verified = verify_artifact_set(
        manifest,
        payload,
        expected_target_id=manifest.target.target_id,
    )
    controller = RuntimeTransactionController(
        adapter=StableFakeAdapter(),
        smoke_runner=PassingSmoke(),
        transaction_id_factory=lambda: "1" * 32,
    )
    controller.install(
        RuntimeTransactionRequest(
            paths=paths,
            manifest=manifest,
            verified_artifacts=verified,
            source_revision=SOURCE_REVISION,
            preflight_snapshot=_passing_snapshot(manifest.target),
        )
    )
    return paths, launchers


def _run_launcher(*command: str) -> subprocess.CompletedProcess[bytes]:
    return subprocess.run(
        command,
        env={"PATH": "/usr/bin:/bin"},
        capture_output=True,
        check=False,
    )


def _root_denied(label: str, root: Path) -> bytes:
    return (
        f"{label}: cannot enter {root}: permission denied (a system-scope install "
        "can only be used by the account that installed it; other accounts must "
        "install their own copy with --scope user)\n"
    ).encode("utf-8")


def _sh_literal(value: str) -> str:
    # The single-quoting every rendered launcher uses for POSIX paths.
    return "'" + value.replace("'", "'\"'\"'") + "'"


@POSIX_INTEGRATION
def test_posix_stable_launchers_run_in_fresh_shell_and_preserve_argv(
    tmp_path: Path,
) -> None:
    paths, launchers = _installed_runtime(tmp_path)
    dangerous = "$(touch SHOULD_NOT_EXIST); value"
    environment = {
        "PATH": "/usr/bin:/bin",
        "LANG": "C.UTF-8",
    }

    product = subprocess.run(
        [str(launchers.exposed_product), "中文 空格", dangerous],
        env=environment,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )
    installer = subprocess.run(
        [str(launchers.exposed_installer), "status", "--json"],
        env=environment,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )

    assert product.returncode == 0
    assert json.loads(product.stdout) == ["中文 空格", dangerous]
    assert installer.returncode == 0
    assert installer.stdout.startswith("INSTALLER ")
    assert json.loads(installer.stdout.removeprefix("INSTALLER ")) == [
        "status",
        "--json",
    ]
    child_failure = subprocess.run(
        [str(launchers.exposed_product), "--exit-23"],
        env=environment,
        capture_output=True,
        text=True,
        check=False,
    )
    assert child_failure.returncode == 23
    assert not (Path(paths.install_root) / "SHOULD_NOT_EXIST").exists()
    inspection = inspect_stable_launchers(
        paths,
        posix_exposure_root=launchers.exposure_root,
    )
    assert inspection.ready is True
    assert inspection.issues == ()
    scope_state = json.loads(
        (Path(paths.state_root) / "scope-state.json").read_text(encoding="utf-8")
    )
    assert scope_state["path_contains_exposure"] is True


@POSIX_INTEGRATION
def test_posix_launcher_rejects_python_escape_and_never_overwrites_collision(
    tmp_path: Path,
) -> None:
    paths, launchers = _installed_runtime(tmp_path)
    pointer = (Path(paths.state_root) / "activation.txt").read_text(
        encoding="ascii"
    )
    release_id = pointer.splitlines()[0]
    python_path = (
        Path(paths.install_root) / "versions" / release_id / "env/bin/python"
    )
    python_path.unlink()
    python_path.symlink_to(Path("/usr/bin/python3"))

    escaped = subprocess.run(
        [str(launchers.product)],
        env={"PATH": "/usr/bin:/bin"},
        capture_output=True,
        text=True,
        check=False,
    )

    assert escaped.returncode != 0
    assert "version root" in escaped.stderr

    other_root = tmp_path / "other"
    payload = tmp_path / "other-payload"
    manifest = _manifest(payload)
    other_paths = resolve_runtime_paths(
        manifest.target,
        "user",
        user_data_root=str(other_root),
    )
    collision_root = tmp_path / "collision-bin"
    collision_root.mkdir()
    owned_by_user = collision_root / "easyqc"
    owned_by_user.write_bytes(b"USER OWNED\n")
    with pytest.raises(ManagedRuntimeError, match="collision"):
        install_stable_launchers(
            other_paths,
            posix_exposure_root=collision_root,
            environment_path=str(collision_root),
        )
    assert owned_by_user.read_bytes() == b"USER OWNED\n"
    assert not (Path(other_paths.state_root) / "scope-state.json").exists()


@POSIX_INTEGRATION
def test_posix_launcher_rejects_malformed_pointer_and_symlinked_authority(
    tmp_path: Path,
) -> None:
    paths, launchers = _installed_runtime(tmp_path)
    root = Path(paths.install_root)
    pointer_path = Path(paths.state_root) / "activation.txt"
    pointer_bytes = pointer_path.read_bytes()
    release_id = pointer_bytes.splitlines()[0].decode("ascii")
    version_root = root / "versions" / release_id

    pointer_path.write_bytes(pointer_bytes + b"extra\n")
    malformed = subprocess.run(
        [str(launchers.product)],
        env={"PATH": "/usr/bin:/bin"},
        capture_output=True,
        text=True,
        check=False,
    )
    assert malformed.returncode != 0
    assert "pointer is malformed" in malformed.stderr
    pointer_path.write_bytes(pointer_bytes)

    receipt = version_root / "install-receipt.json"
    receipt_backup = version_root / "receipt-backup.json"
    receipt.rename(receipt_backup)
    receipt.symlink_to(receipt_backup.name)
    symlinked_receipt = subprocess.run(
        [str(launchers.product)],
        env={"PATH": "/usr/bin:/bin"},
        capture_output=True,
        text=True,
        check=False,
    )
    assert symlinked_receipt.returncode != 0
    assert "receipt" in symlinked_receipt.stderr
    receipt.unlink()
    receipt_backup.rename(receipt)

    entrypoint = version_root / "app/easyqc.py"
    entrypoint_backup = version_root / "app/easyqc-real.py"
    entrypoint.rename(entrypoint_backup)
    entrypoint.symlink_to(entrypoint_backup.name)
    symlinked_entrypoint = subprocess.run(
        [str(launchers.product)],
        env={"PATH": "/usr/bin:/bin"},
        capture_output=True,
        text=True,
        check=False,
    )
    assert symlinked_entrypoint.returncode != 0
    assert "entrypoint" in symlinked_entrypoint.stderr


@POSIX_INTEGRATION
@pytest.mark.parametrize("relative_path", ["bin/easyqc", "bin/easyqc-install"])
def test_posix_launcher_reports_unenterable_install_root(
    tmp_path: Path, relative_path: str
) -> None:
    root = tmp_path / "root's folder"
    root.mkdir(mode=0o700)
    paths = ManagedRuntimePaths(
        target=_native_posix_target(),
        scope="system",
        install_root=str(root),
        state_root=str(root / "state"),
        transaction_lock=str(root / "state" / "transaction.lock"),
    )
    artifact = next(
        item
        for item in render_launcher_artifacts(paths)
        if item.relative_path.as_posix() == relative_path
    )
    # The canonical launcher lives inside the root, so a caller who cannot
    # enter the root can only run the rendered bytes from somewhere else.
    launcher = tmp_path / "outside" / relative_path.rsplit("/", 1)[1]
    launcher.parent.mkdir()
    launcher.write_bytes(artifact.content)
    launcher.chmod(0o755)

    root.chmod(0)
    try:
        denied = _run_launcher(str(launcher), "--version")
    finally:
        root.chmod(0o700)

    assert denied.returncode == 70
    assert denied.stderr == _root_denied(launcher.name, root)
    assert b"activation pointer is missing" not in denied.stderr
    # An enterable root without an activation pointer keeps the pointer message.
    enterable = _run_launcher(str(launcher), "--version")
    assert enterable.returncode == 70
    assert enterable.stderr == (
        f"{launcher.name}: activation pointer is missing or unsafe\n"
    ).encode("utf-8")


@POSIX_INTEGRATION
@pytest.mark.parametrize("launcher_name", ["easyqc", "easyqc-install"])
def test_posix_exposure_wrapper_reports_unenterable_install_root(
    tmp_path: Path, launcher_name: str
) -> None:
    paths, launchers = _installed_runtime(tmp_path)
    root = Path(paths.install_root)
    exposed = launchers.exposure_root / launcher_name
    root.chmod(0)
    try:
        denied = _run_launcher(str(exposed), "--version")
    finally:
        root.chmod(0o700)

    assert denied.returncode == 70
    assert denied.stdout == b""
    assert denied.stderr == _root_denied(launcher_name, root)
    assert b"exec:" not in denied.stderr


@POSIX_INTEGRATION
def test_posix_exposure_wrapper_with_enterable_root_matches_the_previous_wrapper(
    tmp_path: Path,
) -> None:
    paths, launchers = _installed_runtime(tmp_path)
    previous = tmp_path / "previous"
    previous.mkdir()

    def outcome(result: subprocess.CompletedProcess[bytes]):
        return result.returncode, result.stdout, result.stderr

    cases = (
        (launchers.exposed_product, launchers.product, ["中文 空格", "--version"]),
        (launchers.exposed_installer, launchers.installer, ["status", "--json"]),
    )
    for exposed, canonical, arguments in cases:
        legacy = previous / exposed.name
        legacy.write_bytes(
            f"#!/bin/sh\nexec {_sh_literal(str(canonical))} \"$@\"\n".encode(
                "utf-8"
            )
        )
        legacy.chmod(0o755)

        expected = _run_launcher(str(legacy), *arguments)
        actual = _run_launcher(str(exposed), *arguments)

        assert expected.returncode == 0
        assert outcome(actual) == outcome(expected)

    # A missing install root still falls through to ``exec``.  The diagnostic is
    # the shell's own; it cites the script path and the line of the ``exec``.
    shutil.rmtree(Path(paths.install_root))
    # What ``/bin/sh`` reports for an ``exec`` of a missing path is its own:
    # dash (Ubuntu) exits 127 with "exec: PATH: not found", bash 3.2 (macOS)
    # exits 126 with "PATH: cannot execute: No such file or directory".
    for exposed, canonical, arguments in cases:
        expected = _run_launcher(str(previous / exposed.name), *arguments)
        actual = _run_launcher(str(exposed), *arguments)
        shell_diagnostics = (
            f"exec: {canonical}: not found\n".encode("utf-8"),
            f"{canonical}: cannot execute: No such file or directory\n".encode("utf-8"),
        )

        assert expected.returncode in (126, 127)
        assert actual.returncode == expected.returncode
        assert actual.stdout == expected.stdout == b""
        assert expected.stderr.endswith(shell_diagnostics)
        assert actual.stderr.endswith(shell_diagnostics)


@POSIX_INTEGRATION
def test_posix_exposure_wrapper_bytes_are_pinned(tmp_path: Path) -> None:
    root = tmp_path / "opt/easyqc"
    exposure = tmp_path / "usr-local-bin"
    paths = ManagedRuntimePaths(
        target=_native_posix_target(),
        scope="system",
        install_root=str(root),
        state_root=str(root / "state"),
        transaction_lock=str(root / "state" / "transaction.lock"),
    )
    install_stable_launchers(
        paths,
        posix_exposure_root=exposure,
        environment_path=f"/usr/bin:{exposure}",
    )
    denied = (
        "cannot enter $EASYQC_ROOT: permission denied (a system-scope install can "
        "only be used by the account that installed it; other accounts must "
        "install their own copy with --scope user)"
    )
    for launcher_name in ("easyqc", "easyqc-install"):
        assert (exposure / launcher_name).read_bytes() == (
            "#!/bin/sh\n"
            f"EASYQC_ROOT={_sh_literal(str(root))}\n"
            'if [ -d "$EASYQC_ROOT" ] && [ ! -x "$EASYQC_ROOT" ]; then\n'
            f"    printf '%s\\n' \"{launcher_name}: {denied}\" >&2\n"
            "    exit 70\n"
            "fi\n"
            "exec "
            f"{_sh_literal(str(root / 'bin' / launcher_name))} \"$@\"\n"
        ).encode("utf-8")


def test_posix_launcher_bytes_are_pinned() -> None:
    paths = resolve_runtime_paths(RuntimeTargetV1("linux", "22.04", "x86_64"), "system")

    product, installer = (item.content for item in render_launcher_artifacts(paths))

    assert product == (
        """#!/bin/sh
set -eu
EASYQC_ROOT='/opt/easyqc'
fail() {
    printf '%s\\n' "easyqc: $*" >&2
    exit 70
}
if [ -d "$EASYQC_ROOT" ] && [ ! -x "$EASYQC_ROOT" ]; then
    fail "cannot enter $EASYQC_ROOT: permission denied (a system-scope install can only be used by the account that installed it; other accounts must install their own copy with --scope user)"
fi
POINTER="$EASYQC_ROOT/state/activation.txt"
if [ ! -f "$POINTER" ] || [ -L "$POINTER" ]; then
    fail "activation pointer is missing or unsafe"
fi
{
    IFS= read -r RELEASE_ID || fail "activation pointer is malformed"
    IFS= read -r PREVIOUS_ID || fail "activation pointer is malformed"
    IFS= read -r GENERATION || fail "activation pointer is malformed"
    if IFS= read -r EXTRA; then
        : "$EXTRA"
        fail "activation pointer is malformed"
    fi
} < "$POINTER"
case "$RELEASE_ID" in ''|*[!A-Za-z0-9._-]*) fail "active release ID is invalid" ;; esac
case "$PREVIOUS_ID" in -) ;; ''|*[!A-Za-z0-9._-]*) fail "previous release ID is invalid" ;; esac
case "$GENERATION" in ''|*[!0-9]*) fail "activation generation is invalid" ;; esac
VERSION_ROOT="$EASYQC_ROOT/versions/$RELEASE_ID"
if [ ! -d "$VERSION_ROOT" ] || [ -L "$VERSION_ROOT" ]; then
    fail "active version root is missing or unsafe"
fi
VERSION_REAL=$(CDPATH='' cd -P -- "$VERSION_ROOT" && pwd -P) || fail "cannot resolve active version root"
[ "$VERSION_REAL" = "$VERSION_ROOT" ] || fail "active version root escapes install root"
resolve_file() {
    candidate=$1
    links=0
    while [ -L "$candidate" ]; do
        target=$(readlink "$candidate") || return 1
        case "$target" in
            /*) candidate=$target ;;
            *) candidate=$(dirname -- "$candidate")/$target ;;
        esac
        links=$((links + 1))
        [ "$links" -le 40 ] || return 1
    done
    [ -f "$candidate" ] || return 1
    directory=$(CDPATH='' cd -P -- "$(dirname -- "$candidate")" && pwd -P) || return 1
    printf '%s/%s\\n' "$directory" "$(basename -- "$candidate")"
}
RECEIPT="$VERSION_ROOT/install-receipt.json"
if [ ! -f "$RECEIPT" ] || [ -L "$RECEIPT" ]; then
    fail "install receipt is missing or unsafe"
fi
RECEIPT_REAL=$(resolve_file "$RECEIPT") || fail "cannot resolve install receipt"
[ "$RECEIPT_REAL" = "$RECEIPT" ] || fail "install receipt escapes version root"
PYTHON="$VERSION_ROOT/env/bin/python"
PYTHON_REAL=$(resolve_file "$PYTHON") || fail "active Python is missing or unsafe"
case "$PYTHON_REAL" in "$VERSION_REAL"/*) ;; *) fail "active Python escapes version root" ;; esac
ENTRYPOINT="$VERSION_ROOT/app/easyqc.py"
[ ! -L "$ENTRYPOINT" ] || fail "active entrypoint is unsafe"
ENTRYPOINT_REAL=$(resolve_file "$ENTRYPOINT") || fail "active entrypoint is missing or unsafe"
[ "$ENTRYPOINT_REAL" = "$ENTRYPOINT" ] || fail "active entrypoint escapes version root"
exec "$PYTHON_REAL" "$ENTRYPOINT_REAL" "$@"
"""
    ).encode("utf-8")
    assert installer == product.replace(
        b'"easyqc: $*"', b'"easyqc-install: $*"'
    ).replace(b"app/easyqc.py", b"app/easyqc_install.py")


def test_windows_launcher_contract_and_path_transition_are_deterministic() -> None:
    paths = resolve_runtime_paths(
        RuntimeTargetV1("windows", "11", "x86_64"),
        "system",
        environment={"ProgramFiles": r"C:\Program Files"},
    )

    artifacts = render_launcher_artifacts(paths)

    assert [item.relative_path.as_posix() for item in artifacts] == [
        "bin/easyqc.cmd",
        "bin/easyqc-install.cmd",
        "bootstrap/controller/easyqc-launch.ps1",
    ]
    expected_product = (
        "@echo off\r\n"
        "setlocal\r\n"
        'set "EASYQC_ROOT=C:\\Program Files\\EasyQC"\r\n'
        "powershell.exe -NoLogo -NoProfile -NonInteractive "
        '-ExecutionPolicy Bypass -File "%EASYQC_ROOT%\\bootstrap\\controller'
        '\\easyqc-launch.ps1" product %*\r\n'
        "exit /b %ERRORLEVEL%\r\n"
    ).encode("utf-8")
    expected_installer = expected_product.replace(b" product %*", b" installer %*")
    assert artifacts[0].content == expected_product
    assert artifacts[1].content == expected_installer
    assert artifacts[2].content.startswith(b"param(\r\n")
    assert artifacts[2].content.endswith(b"exit $LASTEXITCODE\r\n")
    assert b"Resolve-Path -LiteralPath" in artifacts[2].content
    assert b"easyqc_install.py" in artifacts[2].content
    assert all(b"\n" not in item.content.replace(b"\r\n", b"") for item in artifacts)

    update = next_windows_path(
        r"C:\Tools;C:\Windows",
        r"C:\Program Files\EasyQC\bin",
    )
    assert update.previous == r"C:\Tools;C:\Windows"
    assert update.current == (
        r"C:\Tools;C:\Windows;C:\Program Files\EasyQC\bin"
    )
    assert update.changed is True
    repeated = next_windows_path(update.current, r"c:\program files\easyqc\BIN")
    assert repeated.current == update.current
    assert repeated.changed is False


def test_without_windows_path_removes_only_the_owned_segment() -> None:
    exposure = r"C:\Program Files\EasyQC\bin"

    removed = without_windows_path(
        rf"C:\A;C:\B;C:\C;{exposure};C:\D",
        exposure,
    )
    assert removed == r"C:\A;C:\B;C:\C;C:\D"
    # The spellings ``next_windows_path`` treats as already present.
    for present in (
        r"c:\program files\easyqc\BIN",
        "C:/Program Files/EasyQC/bin/",
        r'"C:\Program Files\EasyQC\bin"',
    ):
        assert next_windows_path(rf"C:\A;{present}", exposure).changed is False
        assert without_windows_path(rf"C:\A;{present};C:\B", exposure) == r"C:\A;C:\B"
    # A parent or a longer directory is a different segment for both functions.
    for absent in (r"C:\Program Files\EasyQC", r"C:\Program Files\EasyQC\bin-tools"):
        assert next_windows_path(rf"C:\A;{absent}", exposure).changed is True
        untouched = rf"{absent};;C:\B;"
        assert without_windows_path(untouched, exposure) == untouched
    assert without_windows_path("", exposure) == ""
    # Only the one segment this installer appended is removed.
    doubled = rf"C:\A;{exposure};C:\B;{exposure}"
    assert without_windows_path(doubled, exposure) == rf"C:\A;C:\B;{exposure}"


class RecordingWindowsPathAdapter:
    """In-memory Windows PATH recording every read and every write attempt."""

    def __init__(self, value: str = "") -> None:
        self.value = value
        self.reads: list[str] = []
        self.writes: list[str] = []
        self.after_write: Callable[[], None] | None = None
        self.failing_write: int | None = None

    def read_path(self, scope: str) -> str:
        assert scope == "user"
        self.reads.append(self.value)
        return self.value

    def write_path(self, scope: str, value: str) -> None:
        assert scope == "user"
        self.writes.append(value)
        if len(self.writes) == self.failing_write:
            raise OSError("injected Windows PATH write failure")
        self.value = value
        if self.after_write is not None:
            self.after_write()


def _windows_install(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> tuple[ManagedRuntimePaths, Path]:
    """Windows-target paths whose files stay inside ``tmp_path`` on any host.

    A drive-letter root is a relative path on POSIX hosts, so the process is
    moved into ``tmp_path`` for the test; Windows hosts use a real directory.
    """

    if sys.platform == "win32":
        root = tmp_path / "EasyQC"
    else:
        monkeypatch.chdir(tmp_path)
        root = Path(r"C:\EasyQC")
    paths = ManagedRuntimePaths(
        target=RuntimeTargetV1("windows", "11", "x86_64"),
        scope="user",
        install_root=str(root),
        state_root=str(root / "state"),
        transaction_lock=str(root / "state" / "transaction.lock"),
    )
    return paths, root


def _failing_windows_install(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    *,
    unusable_record: bool = False,
    failing_write: int | None = None,
) -> tuple[ManagedRuntimePaths, RecordingWindowsPathAdapter]:
    """Prepare an install whose ownership record write fails after PATH changed.

    Another program appends ``C:\\Unrelated`` right after the exposure is
    written.  The record write then either meets an obstructed state directory
    or, with ``unusable_record``, collides with a file that is not a record.
    """

    paths, root = _windows_install(tmp_path, monkeypatch)
    record_path = Path(paths.state_root) / "scope-state.json"
    adapter = RecordingWindowsPathAdapter(r"C:\A;C:\B")

    def other_program_appends() -> None:
        adapter.after_write = None
        adapter.value += r";C:\Unrelated"
        if unusable_record:
            record_path.parent.mkdir(parents=True)
            record_path.write_bytes(b"not canonical JSON")

    if not unusable_record:
        root.mkdir()
        (root / "state").write_bytes(b"not a directory")
    adapter.failing_write = failing_write
    adapter.after_write = other_program_appends
    return paths, adapter


def test_scope_state_collision_adopts_the_valid_record_without_path_write(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    paths, _root = _windows_install(tmp_path, monkeypatch)
    initial = r"C:\A;C:\B"
    adapter = RecordingWindowsPathAdapter(initial)
    record_path = Path(paths.state_root) / "scope-state.json"
    competing: list[bytes] = []

    def competing_installer_finishes() -> None:
        adapter.after_write = None
        install_stable_launchers(
            paths,
            windows_path_adapter=RecordingWindowsPathAdapter(adapter.value),
        )
        competing.append(record_path.read_bytes())

    adapter.after_write = competing_installer_finishes

    launchers = install_stable_launchers(paths, windows_path_adapter=adapter)

    exposure = str(launchers.exposure_root)
    assert competing == [record_path.read_bytes()]
    # Only the forward write that appended the exposure ever happened.
    assert adapter.writes == [rf"{initial};{exposure}"]
    assert next_windows_path(adapter.value, exposure).changed is False
    assert launchers.path_contains_exposure is True
    inspection = inspect_stable_launchers(paths, windows_path_adapter=adapter)
    assert inspection.ready
    assert launchers == inspection.paths


def test_scope_state_failure_restores_path_from_a_fresh_read(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    paths, adapter = _failing_windows_install(tmp_path, monkeypatch)

    with pytest.raises(ManagedRuntimeError, match="scope-state directory"):
        install_stable_launchers(paths, windows_path_adapter=adapter)

    initial = r"C:\A;C:\B"
    unrelated = r"C:\Unrelated"
    exposure = str(Path(paths.install_root) / "bin")
    appended = rf"{initial};{exposure}"
    mutated = rf"{appended};{unrelated}"
    # Two reads happen before anything is written (``_launcher_paths`` and
    # ``previous``); the third re-reads PATH immediately before the restore.
    assert adapter.reads == [initial, initial, mutated]
    assert adapter.writes == [appended, rf"{initial};{unrelated}"]
    assert adapter.value == rf"{initial};{unrelated}"


def test_scope_state_failure_without_exposure_left_never_writes_path(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    paths, adapter = _failing_windows_install(tmp_path, monkeypatch)
    initial = r"C:\A;C:\B"
    exposure = str(Path(paths.install_root) / "bin")
    appended = rf"{initial};{exposure}"
    already_removed = rf"{initial};C:\Unrelated"

    def other_program_replaces_path() -> None:
        adapter.after_write = None
        adapter.value = already_removed

    adapter.after_write = other_program_replaces_path

    with pytest.raises(ManagedRuntimeError, match="scope-state directory"):
        install_stable_launchers(paths, windows_path_adapter=adapter)

    # Nothing is left to remove, so PATH is never written back.
    assert adapter.reads == [initial, initial, already_removed]
    assert adapter.writes == [appended]
    assert adapter.value == already_removed


def test_scope_state_collision_with_unusable_record_still_restores_path(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    paths, adapter = _failing_windows_install(
        tmp_path, monkeypatch, unusable_record=True
    )

    with pytest.raises(ManagedRuntimeError, match="scope state collision"):
        install_stable_launchers(paths, windows_path_adapter=adapter)

    initial = r"C:\A;C:\B"
    exposure = str(Path(paths.install_root) / "bin")
    assert adapter.writes == [
        rf"{initial};{exposure}",
        rf"{initial};C:\Unrelated",
    ]
    assert adapter.value == rf"{initial};C:\Unrelated"


def test_scope_state_collision_with_incomplete_record_is_not_adopted(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    paths, _root = _windows_install(tmp_path, monkeypatch)
    initial = r"C:\A;C:\B"
    adapter = RecordingWindowsPathAdapter(initial)
    exposure = str(Path(paths.install_root) / "bin")

    def competing_installer_loses_path_segment() -> None:
        adapter.after_write = None
        install_stable_launchers(
            paths,
            windows_path_adapter=RecordingWindowsPathAdapter(adapter.value),
        )
        adapter.value = initial

    adapter.after_write = competing_installer_loses_path_segment

    with pytest.raises(ManagedRuntimeError, match="scope state collision"):
        install_stable_launchers(paths, windows_path_adapter=adapter)

    # A record without its PATH segment is no ownership to adopt; nothing is
    # left to restore, so PATH is never written again.
    assert adapter.writes == [rf"{initial};{exposure}"]
    assert adapter.value == initial


def test_failed_path_rollback_is_reported_and_never_writes_the_stale_value(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    paths, adapter = _failing_windows_install(tmp_path, monkeypatch, failing_write=2)

    with pytest.raises(
        ManagedRuntimeError,
        match="scope-state write failed and Windows PATH rollback failed",
    ):
        install_stable_launchers(paths, windows_path_adapter=adapter)

    initial = r"C:\A;C:\B"
    exposure = str(Path(paths.install_root) / "bin")
    appended = rf"{initial};{exposure}"
    mutated = rf"{appended};C:\Unrelated"
    # The failed restore attempted the fresh value minus the exposure; the
    # value read at the start was never written back.
    assert adapter.writes == [appended, rf"{initial};C:\Unrelated"]
    assert adapter.value == mutated


def test_new_file_writer_preserves_bytes_when_windows_text_mode_is_simulated(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    binary_flag = 1 << 29
    binary_descriptors: set[int] = set()
    native_binary_flag = getattr(launcher_module.os, "O_BINARY", 0)
    original_open = launcher_module.os.open
    original_write = launcher_module.os.write

    def simulated_windows_open(
        path: str | bytes | Path,
        flags: int,
        mode: int = 0o777,
    ) -> int:
        binary = bool(flags & binary_flag)
        descriptor = original_open(path, flags & ~binary_flag, mode)
        if binary:
            binary_descriptors.add(descriptor)
        return descriptor

    def simulated_windows_write(descriptor: int, content: bytes) -> int:
        if descriptor not in binary_descriptors:
            content = content.replace(b"\n", b"\r\n")
        return original_write(descriptor, content)

    monkeypatch.setattr(
        launcher_module.os,
        "O_BINARY",
        binary_flag | native_binary_flag,
        raising=False,
    )
    monkeypatch.setattr(launcher_module.os, "open", simulated_windows_open)
    monkeypatch.setattr(launcher_module.os, "write", simulated_windows_write)
    destination = tmp_path / "scope-state.json"
    expected = b'{"line":"one\\ntwo"}\nliteral-crlf\r\n'

    launcher_module._write_new_bytes(
        destination,
        expected,
        mode=0o600,
        label="scope state",
    )

    assert destination.read_bytes() == expected


def test_new_file_writer_still_reports_collision_when_link_finds_existing_file(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    destination = tmp_path / "easyqc"
    foreign = b"created by another installer after the existence check"
    raised: list[OSError] = []

    def colliding_link(source: Path | str, target: Path | str) -> None:
        collision = FileExistsError(errno.EEXIST, os.strerror(errno.EEXIST))
        Path(target).write_bytes(foreign)
        raised.append(collision)
        raise collision

    monkeypatch.setattr(launcher_module.os, "link", colliding_link)

    with pytest.raises(ManagedRuntimeError) as error:
        launcher_module._write_new_bytes(
            destination,
            b"launcher bytes",
            mode=0o755,
            label="canonical launcher",
        )

    assert (
        str(error.value) == "canonical launcher collision appeared during atomic create"
    )
    assert error.value.__cause__ is raised[0]
    assert destination.read_bytes() == foreign
    assert list(tmp_path.iterdir()) == [destination]


@pytest.mark.parametrize("errno_name", ["EPERM", "ENOTSUP"])
def test_new_file_writer_reports_refused_hard_link_without_fallback(
    errno_name: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    code = getattr(errno, errno_name, None)
    if code is None:
        pytest.skip(f"this platform does not define errno.{errno_name}")
    destination = tmp_path / "easyqc"
    raised: list[OSError] = []

    def refusing_link(source: Path | str, target: Path | str) -> None:
        refusal = OSError(code, os.strerror(code), str(source), None, str(target))
        raised.append(refusal)
        raise refusal

    monkeypatch.setattr(launcher_module.os, "link", refusing_link)

    with pytest.raises(ManagedRuntimeError) as error:
        launcher_module._write_new_bytes(
            destination,
            b"launcher bytes",
            mode=0o755,
            label="launcher exposure",
        )

    message = str(error.value)
    assert message.startswith("cannot atomically create launcher exposure")
    assert str(raised[0]) in message
    assert "may not support hard links" in message
    assert "another install location" in message
    assert error.value.__cause__ is raised[0]
    assert not destination.exists()
    assert list(tmp_path.iterdir()) == []
