from __future__ import annotations

from dataclasses import replace
import hashlib
import io
import json
from pathlib import Path
import shlex
import shutil
import sys

import pytest

import core.managed_runtime_cli as managed_runtime_cli
from core.managed_runtime import (
    ManagedRuntimeError,
    MaterializationRequest,
    MaterializationResult,
)
from core.managed_runtime_cli import (
    InstallerContext,
    _acquire_verified_artifacts,
    load_trusted_manifest,
    main,
    parse_installer_arguments,
)
from core.managed_runtime_lock import (
    TransactionLeaseContention,
    acquire_transaction_lease,
)
from core.managed_runtime_platform import (
    HostPreflightSnapshot,
    ManagedRuntimePaths,
    resolve_runtime_paths,
)
from core.managed_runtime_transaction import RuntimeSmokeCommandResult
from models.managed_runtime import ReleaseManifestV1, RuntimeTargetV1


MIB = 1024 * 1024


def _native_target() -> RuntimeTargetV1:
    if sys.platform == "win32":
        return RuntimeTargetV1("windows", "11", "x86_64")
    if sys.platform == "darwin":
        return RuntimeTargetV1("macos", "13", "arm64")
    if sys.platform.startswith("linux"):
        return RuntimeTargetV1("linux", "22.04", "x86_64")
    raise RuntimeError("managed-runtime CLI fixture requires a supported host")


TARGET = _native_target()


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _payload(
    root: Path,
    version: str,
    *,
    channel: str = "stable",
) -> ReleaseManifestV1:
    root.mkdir(parents=True)
    uv_filename = "uv.exe" if TARGET.os == "windows" else "uv"
    files = {
        uv_filename: b"uv",
        "python.tar.gz": b"python",
        "easyqc-source.tar.gz": f"source-{version}".encode(),
        "requirements.lock": b"lock",
        "dependency.whl": b"wheel",
    }
    for filename, data in files.items():
        (root / filename).write_bytes(data)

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
            "release_id": f"easyqc-{version}-stable-{TARGET.os}",
            "channel": channel,
            "target": TARGET.to_json_object(),
            "easyqc": {
                "version": version,
                "source_filename": "easyqc-source.tar.gz",
                "source_sha256": _sha256(files["easyqc-source.tar.gz"]),
                "entrypoint": "easyqc.py",
            },
            "uv": {
                "version": "0.11.29",
                "filename": uv_filename,
                "size_bytes": len(files[uv_filename]),
                "sha256": _sha256(files[uv_filename]),
            },
            "python": {
                "version": "3.13.13",
                "build": "20260720",
                "key": {
                    "linux": "cpython-3.13.13-linux-x86_64-gnu",
                    "windows": "cpython-3.13.13-windows-x86_64-none",
                    "macos": "cpython-3.13.13-darwin-aarch64-none",
                }[TARGET.os],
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
    (root / "release-manifest.json").write_bytes(manifest.canonical_bytes)
    return manifest


class FakeStableAdapter:
    def materialize(self, request: MaterializationRequest) -> MaterializationResult:
        if request.manifest.target.os == "windows":
            environment_python = (
                request.version_root / "env" / "Scripts" / "python.exe"
            )
            environment_python.parent.mkdir(parents=True)
            shutil.copy2(Path(sys.executable).resolve(), environment_python)
        else:
        # A copied interpreter binary cannot relocate its standard library on
        # uv-managed standalone CPython (build prefix is absent), which fails
        # with "No module named 'encodings'" on CI runners. The shell wrapper
        # keeps the executable inside the version root and execs the real
        # interpreter with argv preserved.
            runtime_python = request.version_root / "runtime/python"
            runtime_python.parent.mkdir()
            native_python = shlex.quote(str(Path(sys.executable).resolve()))
            runtime_python.write_text(
                f'#!/bin/sh\nexec {native_python} "$@"\n',
                encoding="utf-8",
            )
            runtime_python.chmod(0o755)
            environment_python = request.version_root / "env/bin/python"
            environment_python.parent.mkdir(parents=True)
            environment_python.symlink_to(runtime_python)
        app_root = request.version_root / "app"
        app_root.mkdir()
        entrypoint = app_root / "easyqc.py"
        entrypoint.write_text(
            "import sys\n"
            f"VERSION = {request.manifest.easyqc.version!r}\n"
            "print(VERSION if '--version' in sys.argv else 'APP')\n",
            encoding="utf-8",
        )
        (app_root / "easyqc_install.py").write_text(
            "raise SystemExit(0)\n",
            encoding="utf-8",
        )
        return MaterializationResult(environment_python, entrypoint)


class QueueSmoke:
    def __init__(self, outcomes: list[bool]) -> None:
        self.outcomes = outcomes

    def run(
        self,
        python_executable: Path,
        entrypoint: Path,
        expected_version: str,
        timeout_seconds: float,
    ) -> tuple[RuntimeSmokeCommandResult, ...]:
        passed = self.outcomes.pop(0)
        code = 0 if passed else 31
        return (
            RuntimeSmokeCommandResult(
                "version",
                (str(python_executable), str(entrypoint), "--version"),
                code,
                f"{expected_version}\n" if passed else "",
                "" if passed else "injected smoke failure",
            ),
            RuntimeSmokeCommandResult(
                "qt-offscreen",
                (str(python_executable), "-c", "<fixed-qt-smoke>"),
                code,
                "QT_OFFSCREEN_OK 6.11.1\n" if passed else "",
                "" if passed else "injected smoke failure",
            ),
        )


class MemoryWindowsPathAdapter:
    def __init__(self) -> None:
        self.value = ""

    def read_path(self, scope: str) -> str:
        assert scope in {"user", "system"}
        return self.value

    def write_path(self, scope: str, value: str) -> None:
        assert scope in {"user", "system"}
        self.value = value


def _passing_snapshot() -> HostPreflightSnapshot:
    if TARGET.os == "windows":
        return HostPreflightSnapshot(
            os_name="windows",
            os_version="11",
            distribution_id=None,
            arch="x86_64",
            available_free_bytes=2 * 1024 * MIB,
            root_writable=True,
            privileged=False,
            root_is_safe=True,
            available_native_libraries=(),
        )
    if TARGET.os == "macos":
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


def _context(
    install_root: Path,
    exposure_root: Path,
    smoke: QueueSmoke,
    *,
    snapshot: HostPreflightSnapshot | None = None,
    scope: str = "user",
) -> InstallerContext:
    windows_path_adapter = (
        MemoryWindowsPathAdapter() if TARGET.os == "windows" else None
    )

    def paths(target: RuntimeTargetV1, requested_scope: str) -> ManagedRuntimePaths:
        assert target == TARGET
        assert requested_scope == scope
        if requested_scope == "user":
            return resolve_runtime_paths(
                target,
                requested_scope,
                user_data_root=str(install_root),
            )
        return ManagedRuntimePaths(
            target=target,
            scope=requested_scope,
            install_root=str(install_root),
            state_root=str(install_root / "state"),
            transaction_lock=str(install_root / "state/transaction.lock"),
        )

    return InstallerContext(
        target_detector=lambda: TARGET,
        path_resolver=paths,
        snapshot_provider=lambda _paths: snapshot or _passing_snapshot(),
        adapter=FakeStableAdapter(),
        smoke_runner=smoke,
        posix_exposure_root=exposure_root,
        environment_path=f"/usr/bin:{exposure_root}",
        windows_path_adapter=windows_path_adapter,
    )


def _run(
    argv: list[str],
    context: InstallerContext,
) -> tuple[int, str, str]:
    stdout = io.StringIO()
    stderr = io.StringIO()
    code = main(argv, context=context, stdout=stdout, stderr=stderr)
    return code, stdout.getvalue(), stderr.getvalue()


def _assert_success(
    argv: list[str],
    context: InstallerContext,
) -> tuple[int, str, str]:
    result = _run(argv, context)
    assert result[0] == 0, result[2]
    return result


def _mutation_args(
    command: str,
    payload: Path,
    manifest: ReleaseManifestV1,
) -> list[str]:
    return [
        command,
        "--manifest",
        str(payload / "release-manifest.json"),
        "--manifest-sha256",
        manifest.sha256,
        "--offline-payload",
        str(payload),
    ]


class FakeTransport:
    """Serve canned artifact bytes and record every requested URL."""

    def __init__(self, responses: dict[str, bytes]) -> None:
        self.responses = responses
        self.calls: list[str] = []

    def stream(
        self,
        url: str,
        *,
        allowed_hosts: tuple[str, ...],
        timeout_seconds: float,
        maximum_bytes: int,
    ):
        self.calls.append(url)
        data = self.responses[url]
        midpoint = max(1, len(data) // 2)
        yield data[:midpoint]
        yield data[midpoint:]


def _physical_filenames(manifest: ReleaseManifestV1) -> list[str]:
    return [
        manifest.uv.filename,
        manifest.python.filename,
        *(item.filename for item in manifest.artifacts),
    ]


def _online_payload(
    root: Path,
    version: str,
) -> tuple[ReleaseManifestV1, FakeTransport]:
    """Rewrite the offline payload as a stable manifest with HTTPS sources."""
    offline = _payload(root, version)
    filenames = _physical_filenames(offline)

    def url(filename: str) -> str:
        return f"https://files.example.org/{filename}"

    record = offline.to_json_object()
    record["sources"] = [
        {
            "artifact_filename": filename,
            "https_urls": [url(filename)],
            "allowed_hosts": ["files.example.org"],
        }
        for filename in filenames
    ]
    served = {url(filename): (root / filename).read_bytes() for filename in filenames}
    record["required_free_bytes"] += sum(len(data) for data in served.values())
    manifest = ReleaseManifestV1.from_json_object(record)
    (root / "release-manifest.json").write_bytes(manifest.canonical_bytes)
    return manifest, FakeTransport(served)


def _online_args(payload: Path, manifest: ReleaseManifestV1) -> list[str]:
    return [
        "install",
        "--manifest",
        str(payload / "release-manifest.json"),
        "--manifest-sha256",
        manifest.sha256,
    ]


def _online_context(
    install_root: Path,
    tmp_path: Path,
    transport: FakeTransport,
    smoke: QueueSmoke,
) -> InstallerContext:
    return replace(
        _context(install_root, tmp_path / "bin", smoke),
        transport=transport,
    )


def test_trusted_stable_install_and_status_json_are_receipt_backed(
    tmp_path: Path,
) -> None:
    payload = tmp_path / "payload-v1"
    manifest = _payload(payload, "1.0.0")
    install_root = tmp_path / "安装 root"
    exposure = tmp_path / "用户 bin"
    context = _context(install_root, exposure, QueueSmoke([True]))

    code, stdout, stderr = _run(
        _mutation_args("install", payload, manifest),
        context,
    )

    assert code == 0, stderr
    assert "install complete" in stdout
    assert stderr == ""
    code, stdout, stderr = _run(["status", "--json"], context)
    status = json.loads(stdout)
    assert code == 0
    assert stderr == ""
    assert status == {
        "schema_version": 1,
        "installation_state": "ready",
        "installed": True,
        "target_id": TARGET.target_id,
        "scope": "user",
        "install_root": str(install_root),
        "launcher_ready": True,
        "path_contains_exposure": True,
        "launcher_issues": [],
        "active_release_id": manifest.release_id,
        "previous_release_id": None,
        "generation": 1,
        "valid_release_ids": [manifest.release_id],
        "incomplete_release_ids": [],
        "retained_failure_names": [],
    }


def test_failed_update_preserves_pointer_then_repair_update_and_rollback_work(
    tmp_path: Path,
) -> None:
    install_root = tmp_path / "install"
    exposure = tmp_path / "bin"
    payload_v1 = tmp_path / "payload-v1"
    payload_v2 = tmp_path / "payload-v2"
    payload_v3 = tmp_path / "payload-v3"
    manifest_v1 = _payload(payload_v1, "1.0.0")
    manifest_v2 = _payload(payload_v2, "2.0.0")
    manifest_v3 = _payload(payload_v3, "3.0.0")
    context = _context(
        install_root,
        exposure,
        QueueSmoke([True, False, True, True]),
    )
    _assert_success(
        _mutation_args("install", payload_v1, manifest_v1),
        context,
    )
    pointer_path = install_root / "state/activation.txt"
    original_pointer = pointer_path.read_bytes()

    code, _stdout, stderr = _run(
        _mutation_args("update", payload_v2, manifest_v2),
        context,
    )

    assert code == 1
    assert "smoke" in stderr
    assert pointer_path.read_bytes() == original_pointer
    _assert_success(
        _mutation_args("repair", payload_v2, manifest_v2),
        context,
    )
    _assert_success(
        _mutation_args("update", payload_v3, manifest_v3),
        context,
    )
    _assert_success(["rollback"], context)
    status = json.loads(_run(["status", "--json"], context)[1])
    assert status["active_release_id"] == manifest_v2.release_id
    assert status["previous_release_id"] == manifest_v3.release_id
    assert status["generation"] == 4
    assert status["retained_failure_names"]


class LeftoverStableAdapter(FakeStableAdapter):
    """Leave one partial file and raise ``failure`` on the first materialization."""

    def __init__(self, failure: BaseException) -> None:
        self.failure = failure
        self.calls = 0

    def materialize(self, request: MaterializationRequest) -> MaterializationResult:
        self.calls += 1
        if self.calls == 1:
            (request.version_root / "partial.bin").write_bytes(b"half-written")
            raise self.failure
        return super().materialize(request)


@pytest.mark.parametrize("failure", ["materialize", "smoke", "interrupt"])
def test_install_retry_after_failed_first_install_retains_leftover(
    failure: str,
    tmp_path: Path,
) -> None:
    payload = tmp_path / "payload"
    manifest = _payload(payload, "1.0.0")
    install_root = tmp_path / "install"
    if failure == "smoke":
        context = _context(install_root, tmp_path / "bin", QueueSmoke([False, True]))
    else:
        context = replace(
            _context(install_root, tmp_path / "bin", QueueSmoke([True])),
            adapter=LeftoverStableAdapter(
                KeyboardInterrupt()
                if failure == "interrupt"
                else ManagedRuntimeError("injected materialization failure")
            ),
        )
    argv = _mutation_args("install", payload, manifest)
    final_root = install_root / "versions" / manifest.release_id

    if failure == "interrupt":
        with pytest.raises(KeyboardInterrupt):
            _run(argv, context)
    else:
        code, _stdout, stderr = _run(argv, context)
        assert code == 1
        assert failure in stderr

    assert final_root.is_dir()
    assert not (final_root / "install-receipt.json").exists()
    status = json.loads(_run(["status", "--json"], context)[1])
    assert status["incomplete_release_ids"] == [manifest.release_id]

    code, stdout, stderr = _run(argv, context)

    assert code == 0, stderr
    assert "install complete" in stdout
    assert stderr == ""
    assert (final_root / "install-receipt.json").is_file()
    retained = list(
        (install_root / "versions").glob(f".staging-{manifest.release_id}-failed-*")
    )
    assert len(retained) == 1
    if failure == "smoke":
        assert (retained[0] / "smoke-report.json").is_file()
    else:
        assert (retained[0] / "partial.bin").read_bytes() == b"half-written"
    status = json.loads(_run(["status", "--json"], context)[1])
    assert status["installation_state"] == "ready"
    assert status["valid_release_ids"] == [manifest.release_id]
    assert status["incomplete_release_ids"] == []
    assert status["retained_failure_names"] == [retained[0].name]


def test_bad_hash_and_candidate_are_rejected_before_install_or_exposure_writes(
    tmp_path: Path,
) -> None:
    install_root = tmp_path / "install"
    exposure = tmp_path / "bin"
    stable_payload = tmp_path / "stable"
    candidate_payload = tmp_path / "candidate"
    stable = _payload(stable_payload, "1.0.0")
    candidate = _payload(candidate_payload, "2.0.0", channel="candidate")
    context = _context(install_root, exposure, QueueSmoke([]))
    bad_hash_args = _mutation_args("install", stable_payload, stable)
    bad_hash_args[bad_hash_args.index(stable.sha256)] = "0" * 64

    code, _stdout, stderr = _run(bad_hash_args, context)
    assert code == 1
    assert "trusted manifest SHA-256" in stderr
    assert not install_root.exists()
    assert not exposure.exists()

    code, _stdout, stderr = _run(
        _mutation_args("install", candidate_payload, candidate),
        context,
    )
    assert code == 1
    assert "stable" in stderr
    assert not install_root.exists()
    assert not exposure.exists()


def test_system_permission_failure_never_falls_back_or_writes(
    tmp_path: Path,
) -> None:
    payload = tmp_path / "payload"
    manifest = _payload(payload, "1.0.0")
    install_root = tmp_path / "system-root"
    exposure = tmp_path / "system-bin"
    snapshot = replace(
        _passing_snapshot(),
        root_writable=False,
        privileged=False,
    )
    context = _context(
        install_root,
        exposure,
        QueueSmoke([]),
        snapshot=snapshot,
        scope="system",
    )
    args = [*_mutation_args("install", payload, manifest), "--scope", "system"]

    code, _stdout, stderr = _run(args, context)

    assert code == 1
    assert "SCOPE_PERMISSION" in stderr
    assert not install_root.exists()
    assert not exposure.exists()


def test_not_installed_status_is_read_only_and_parser_errors_exit_two(
    tmp_path: Path,
) -> None:
    install_root = tmp_path / "absent"
    exposure = tmp_path / "bin"
    context = _context(install_root, exposure, QueueSmoke([]))

    code, stdout, stderr = _run(["status", "--json"], context)

    assert code == 0
    assert stderr == ""
    assert json.loads(stdout)["installation_state"] == "not-installed"
    assert not install_root.exists()
    assert not exposure.exists()
    with pytest.raises(SystemExit) as no_command:
        parse_installer_arguments([])
    assert no_command.value.code == 2
    with pytest.raises(SystemExit) as missing_hash:
        parse_installer_arguments(["install", "--manifest", "manifest.json"])
    assert missing_hash.value.code == 2


def test_trusted_manifest_loader_rejects_symlink_and_noncanonical_bytes(
    tmp_path: Path,
) -> None:
    payload = tmp_path / "payload"
    manifest = _payload(payload, "1.0.0")
    link = tmp_path / "manifest-link.json"
    link.symlink_to(payload / "release-manifest.json")
    with pytest.raises(ManagedRuntimeError, match="regular non-symlink"):
        load_trusted_manifest(link, manifest.sha256)

    noncanonical = tmp_path / "noncanonical.json"
    noncanonical.write_text(
        json.dumps(manifest.to_json_object(), indent=2),
        encoding="utf-8",
    )
    digest = _sha256(noncanonical.read_bytes())
    with pytest.raises(ManagedRuntimeError, match="canonical"):
        load_trusted_manifest(noncanonical, digest)


def test_online_install_builds_missing_download_cache_under_absent_root(
    tmp_path: Path,
) -> None:
    payload = tmp_path / "payload"
    manifest, transport = _online_payload(payload, "1.0.0")
    install_root = tmp_path / "install"
    context = _online_context(install_root, tmp_path, transport, QueueSmoke([True]))
    assert not install_root.exists()

    code, stdout, stderr = _run(_online_args(payload, manifest), context)

    assert code == 0, stderr
    assert "install complete" in stdout
    assert stderr == ""
    cache = install_root / "downloads" / manifest.release_id
    filenames = sorted(_physical_filenames(manifest))
    assert sorted(item.name for item in cache.iterdir()) == filenames
    for filename in filenames:
        served = transport.responses[f"https://files.example.org/{filename}"]
        assert (cache / filename).stat().st_size == len(served)
        assert (cache / filename).read_bytes() == served
    assert sorted(url.rsplit("/", 1)[-1] for url in transport.calls) == filenames


def test_online_acquisition_reuses_verified_cache_without_transport(
    tmp_path: Path,
) -> None:
    payload = tmp_path / "payload"
    manifest, transport = _online_payload(payload, "1.0.0")
    install_root = tmp_path / "install"
    context = _online_context(install_root, tmp_path, transport, QueueSmoke([]))
    paths = ManagedRuntimePaths(
        target=TARGET,
        scope="user",
        install_root=str(install_root),
        state_root=str(install_root / "state"),
        transaction_lock=str(install_root / "state/transaction.lock"),
    )

    first = _acquire_verified_artifacts(paths, manifest, None, context)
    downloads = list(transport.calls)
    second = _acquire_verified_artifacts(paths, manifest, None, context)

    assert len(downloads) == len(first.artifacts)
    assert transport.calls == downloads
    assert second == first


def test_offline_install_leaves_no_download_cache(tmp_path: Path) -> None:
    payload = tmp_path / "payload"
    manifest = _payload(payload, "1.0.0")
    install_root = tmp_path / "install"
    context = _context(install_root, tmp_path / "bin", QueueSmoke([True]))

    _assert_success(_mutation_args("install", payload, manifest), context)

    assert install_root.is_dir()
    assert "downloads" not in {item.name for item in install_root.iterdir()}


@pytest.mark.parametrize("obstruction", ["symlink", "regular-file"])
def test_online_install_refuses_obstructed_download_cache_before_transport(
    tmp_path: Path,
    obstruction: str,
) -> None:
    payload = tmp_path / "payload"
    manifest, transport = _online_payload(payload, "1.0.0")
    install_root = tmp_path / "install"
    downloads = install_root / "downloads"
    symlink_target = tmp_path / "elsewhere"
    install_root.mkdir()
    if obstruction == "symlink":
        symlink_target.mkdir()
        try:
            downloads.symlink_to(symlink_target, target_is_directory=True)
        except OSError:
            pytest.skip("symlink creation is unavailable")
    else:
        downloads.write_bytes(b"not a directory")
    entries_before = {
        item.name: item.lstat().st_ino for item in install_root.iterdir()
    }
    context = _online_context(install_root, tmp_path, transport, QueueSmoke([True]))

    code, _stdout, stderr = _run(_online_args(payload, manifest), context)

    assert code == 1
    assert stderr.startswith("easyqc-install: error: ")
    # The message must name the obstructed directory itself, not a path below it.
    assert stderr.rstrip("\n").endswith(str(downloads))
    assert transport.calls == []
    entries_after = {item.name: item.lstat().st_ino for item in install_root.iterdir()}
    assert entries_after == entries_before
    if obstruction == "symlink":
        assert list(symlink_target.iterdir()) == []


def test_online_install_builds_absent_ancestors_of_install_root(
    tmp_path: Path,
) -> None:
    payload = tmp_path / "payload"
    manifest, transport = _online_payload(payload, "1.0.0")
    install_root = tmp_path / "share" / "easyqc"
    context = _online_context(install_root, tmp_path, transport, QueueSmoke([True]))
    assert not install_root.parent.exists()

    code, stdout, stderr = _run(_online_args(payload, manifest), context)

    assert code == 0, stderr
    assert "install complete" in stdout
    cache = install_root / "downloads" / manifest.release_id
    chain = (install_root.parent, install_root, install_root / "downloads", cache)
    assert all(item.is_dir() and not item.is_symlink() for item in chain)
    filenames = sorted(_physical_filenames(manifest))
    assert sorted(item.name for item in cache.iterdir()) == filenames
    for filename in filenames:
        served = transport.responses[f"https://files.example.org/{filename}"]
        assert (cache / filename).read_bytes() == served
    assert sorted(url.rsplit("/", 1)[-1] for url in transport.calls) == filenames


class RecordingWindowsPathAdapter:
    """In-memory Windows PATH recording every read and every write."""

    def __init__(self) -> None:
        self.value = ""
        self.reads: list[str] = []
        self.writes: list[str] = []

    def read_path(self, scope: str) -> str:
        assert scope in {"user", "system"}
        self.reads.append(self.value)
        return self.value

    def write_path(self, scope: str, value: str) -> None:
        assert scope in {"user", "system"}
        self.writes.append(value)
        self.value = value


def _observe_launcher_install(
    monkeypatch: pytest.MonkeyPatch,
    install_root: Path,
) -> list[tuple[bool, list[str] | None]]:
    """Count launcher installations with the lease and report state at each."""

    observations: list[tuple[bool, list[str] | None]] = []
    real_install_stable_launchers = managed_runtime_cli.install_stable_launchers

    def install_stable_launchers(paths: ManagedRuntimePaths, **kwargs: object) -> object:
        try:
            with acquire_transaction_lease(paths):
                lease_held = False
        except TransactionLeaseContention:
            lease_held = True
        logs = install_root / "state" / "logs"
        observations.append(
            (
                lease_held,
                (
                    sorted(item.name for item in logs.iterdir())
                    if logs.exists()
                    else None
                ),
            )
        )
        return real_install_stable_launchers(paths, **kwargs)

    monkeypatch.setattr(
        managed_runtime_cli, "install_stable_launchers", install_stable_launchers
    )
    return observations


def test_install_prepares_launchers_once_under_lease_before_any_report(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    payload_v1 = tmp_path / "payload-v1"
    payload_v2 = tmp_path / "payload-v2"
    manifest_v1 = _payload(payload_v1, "1.0.0")
    manifest_v2 = _payload(payload_v2, "2.0.0")
    install_root = tmp_path / "install"
    context = replace(
        _context(install_root, tmp_path / "bin", QueueSmoke([True, True])),
        environment_path="/usr/bin",
    )
    observations = _observe_launcher_install(monkeypatch, install_root)

    code, stdout, stderr = _run(
        _mutation_args("install", payload_v1, manifest_v1),
        context,
    )

    assert code == 0, stderr
    # The PATH hint is still printed, once the transaction has finished.
    warning, completion = stdout.split("\n")[:2]
    assert warning.startswith(
        "warning: launcher exposure directory is not on PATH; add "
    )
    assert warning.endswith(" to a new shell")
    assert completion.startswith(
        f"install complete: release={manifest_v1.release_id} generation=1 log="
    )
    _assert_success(_mutation_args("update", payload_v2, manifest_v2), context)
    _assert_success(["rollback"], context)

    # Launchers are prepared for ``install`` alone, exactly once, while the
    # lease is held and before the transaction report directory exists.
    assert observations == [(True, None)]


def test_install_with_held_lease_never_prepares_launchers(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    payload = tmp_path / "payload"
    manifest = _payload(payload, "1.0.0")
    install_root = tmp_path / "install"
    exposure = tmp_path / "bin"
    path_adapter = RecordingWindowsPathAdapter()
    context = replace(
        _context(install_root, exposure, QueueSmoke([True])),
        windows_path_adapter=path_adapter,
    )
    observations = _observe_launcher_install(monkeypatch, install_root)
    assert context.path_resolver is not None
    paths = context.path_resolver(TARGET, "user")

    with acquire_transaction_lease(paths):
        code, stdout, stderr = _run(
            _mutation_args("install", payload, manifest),
            context,
        )

    assert code == 1
    assert "already held" in stderr
    assert stdout == ""
    assert observations == []
    assert not (install_root / "bin").exists()
    assert not exposure.exists()
    assert (path_adapter.reads, path_adapter.writes, path_adapter.value) == (
        [],
        [],
        "",
    )


def test_launcher_failure_during_install_writes_no_transaction_report(
    tmp_path: Path,
) -> None:
    payload = tmp_path / "payload"
    manifest = _payload(payload, "1.0.0")
    install_root = tmp_path / "install"
    context = _context(install_root, tmp_path / "bin", QueueSmoke([]))
    record = install_root / "state" / "scope-state.json"
    record.parent.mkdir(parents=True)
    record.write_bytes(b"not canonical JSON")

    code, stdout, stderr = _run(
        _mutation_args("install", payload, manifest),
        context,
    )

    # The launcher failure is reported as is; only the lease touched state.
    assert code == 1
    assert stderr == (
        "easyqc-install: error: scope state is not valid canonical JSON\n"
    )
    assert stdout == ""
    assert sorted(item.name for item in (install_root / "state").iterdir()) == [
        "scope-state.json",
        "transaction.lock",
    ]
    assert not (install_root / "versions").exists()


def test_install_fails_loud_when_the_transaction_skipped_launchers(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    payload = tmp_path / "payload"
    manifest = _payload(payload, "1.0.0")
    install_root = tmp_path / "install"
    context = _context(install_root, tmp_path / "bin", QueueSmoke([]))

    class SkippingController:
        def install(
            self,
            request: object,
            *,
            prepare_installation: object = None,
        ) -> None:
            return None

    monkeypatch.setattr(
        managed_runtime_cli, "_controller", lambda _context: SkippingController()
    )

    code, stdout, stderr = _run(
        _mutation_args("install", payload, manifest),
        context,
    )

    assert code == 1
    assert stderr == (
        "easyqc-install: error: install finished without preparing "
        "stable launchers\n"
    )
    assert stdout == ""
