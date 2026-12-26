"""Attach the built installers to the GitHub Release of a tag.

Runs in the installer workflow (``.github/workflows/native-installers.yml``)
once every platform has built.  The manual sends users to the Releases page for
installers; the workflow itself only keeps them as run artifacts, which expire.
Each installer is checked against the checksum and the manifest built with it
before anything is sent.  Fail loud: a missing installer, one that no longer
matches, an unexpected answer from the API or an upload whose reported size
differs stops with a non-zero status.  The token travels in the Authorization
header and is never printed.

    python packaging/publish_release_assets.py --tag v1.4.1 --directory release

The repository comes from ``GITHUB_REPOSITORY`` and the token from ``GH_TOKEN``
or ``GITHUB_TOKEN``, as GitHub Actions sets them.
"""

from __future__ import annotations

import argparse
from collections.abc import Iterable
from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import sys
from typing import Callable
import urllib.error
import urllib.parse
import urllib.request

PROJECT_ROOT = Path(__file__).resolve().parents[1]
from build_native_installer import NativeInstallerError, normalize_version  # noqa: E402

TARGETS: tuple[str, ...] = ("linux-x86_64", "windows-x86_64", "macos-arm64")
INSTALLER_SUFFIX: dict[str, str] = {
    "linux-x86_64": ".deb",
    "windows-x86_64": "-setup.exe",
    "macos-arm64": ".dmg",
}
PLATFORM_LABEL: dict[str, str] = {
    "linux-x86_64": "Ubuntu 22.04 / 24.04（x86_64）",
    "windows-x86_64": "Windows 11（x86_64）",
    "macos-arm64": "macOS 13 及以上（Apple 芯片）",
}
CHECKSUMS_NAME = "SHA256SUMS"
API_URL = "https://api.github.com"
UPLOADS_URL = "https://uploads.github.com"

# (method, url, headers, body) -> (status, payload); the default sends it.
Transport = Callable[[str, str, dict, "bytes | None"], "tuple[int, bytes]"]


class PublishError(RuntimeError):
    """The installers were not published; the message says why and never holds the token."""


@dataclass(frozen=True)
class Asset:
    """One file to attach: its name in the release, where it is, and what it must weigh."""

    name: str
    path: Path
    size: int
    sha256: str


def installer_name(version: str, target: str) -> str:
    return f"EasyQC-{version}-{target}{INSTALLER_SUFFIX[target]}"


def tag_version(tag: str) -> str:
    """The version a release tag names: ``v`` and MAJOR.MINOR.PATCH as the installer accepts."""

    if not isinstance(tag, str) or not tag.startswith("v"):
        raise PublishError(f"tag {tag!r} is not a release tag: it must start with 'v'")
    try:
        return normalize_version(tag[1:])
    except NativeInstallerError as exc:
        raise PublishError(f"tag {tag!r} is not a release tag: {exc}") from exc


def _sha256(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def collect_assets(directory: Path, version: str) -> tuple[tuple[Asset, ...], str]:
    """The three installers below ``directory/<target>`` and the text of the combined checksums.

    Each installer must be there exactly once, must match the ``SHA256SUMS``
    built with it, and its ``artifact-manifest.json`` must describe that very
    file.  The manifests share one file name, so they are given one per target.
    The returned order is the installers in ``TARGETS`` order, then the manifests.
    """

    directory = Path(directory)
    installers: list[Asset] = []
    manifests: list[Asset] = []
    lines: list[str] = []
    for target in TARGETS:
        name = installer_name(version, target)
        below = directory / target
        found = sorted(below.rglob(name)) if below.is_dir() else []
        if len(found) != 1:
            raise PublishError(
                f"{target}: expected one {name} below {below}, found {len(found)}"
            )
        path = found[0]
        payload = path.read_bytes()
        digest = _sha256(payload)
        checksums = path.parent / CHECKSUMS_NAME
        recorded = checksums.read_text(encoding="utf-8") if checksums.is_file() else ""
        if f"{digest}  {name}" not in recorded.splitlines():
            raise PublishError(
                f"{target}: {name} does not match its {CHECKSUMS_NAME} ({digest[:12]}…)"
            )
        manifest_path = path.parent / "artifact-manifest.json"
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise PublishError(
                f"{target}: cannot read {manifest_path.name} built with {name}: {exc}"
            ) from exc
        expected = {
            "artifact": name,
            "sha256": digest,
            "size_bytes": len(payload),
            "version": version,
            "target": target,
        }
        if not isinstance(manifest, dict):
            raise PublishError(f"{target}: {manifest_path.name} is not a JSON object")
        wrong = sorted(key for key, value in expected.items() if manifest.get(key) != value)
        if wrong:
            raise PublishError(
                f"{target}: {manifest_path.name} disagrees with {name} on {', '.join(wrong)}"
            )
        installers.append(Asset(name, path, len(payload), digest))
        lines.append(f"{digest}  {name}")
        manifest_bytes = manifest_path.read_bytes()
        manifests.append(
            Asset(f"EasyQC-{version}-{target}.manifest.json", manifest_path, len(manifest_bytes), _sha256(manifest_bytes))
        )
    return (*installers, *manifests), "\n".join(lines) + "\n"


def release_notes(version: str, installers: Iterable[Asset]) -> str:
    """What the release says: the installers, how to check them, that they are not signed."""

    lines = [
        f"EasyQC {version}",
        "",
        "安装包（未经开发者签名；首次打开的方法见用户手册 11.2 节）：",
    ]
    lines.extend(
        f"- {PLATFORM_LABEL[target]}：{asset.name}"
        for asset, target in zip(installers, TARGETS)
    )
    lines.extend(
        [
            "",
            "核对下载是否完整：`sha256sum --check SHA256SUMS`"
            "（macOS 为 `shasum -a 256 -c SHA256SUMS`）；"
            "只下载了其中一个文件时，核对 `SHA256SUMS` 里对应的那一行。",
            "",
            "每个平台的 `*.manifest.json` 记录安装包的校验和、大小和构建它的提交。",
        ]
    )
    return "\n".join(lines) + "\n"


def _send(method: str, url: str, headers: dict, body: bytes | None) -> tuple[int, bytes]:
    """The transport used outside tests: one request, any status answered by the API returned."""

    request = urllib.request.Request(url, data=body, headers=headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=300) as response:
            return response.status, response.read()
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read()


class GitHub:
    """The few release endpoints the publisher uses, against one repository."""

    def __init__(
        self,
        repository: str,
        token: str,
        *,
        api_url: str = API_URL,
        uploads_url: str = UPLOADS_URL,
        transport: Transport | None = None,
    ) -> None:
        owner, separator, name = repository.partition("/")
        if not separator or not owner or not name or "/" in name:
            raise PublishError(f"repository must be OWNER/NAME, got {repository!r}")
        if not token:
            raise PublishError("a token is required")
        self._repository = f"{owner}/{name}"
        self._api_url = api_url.rstrip("/")
        self._uploads_url = uploads_url.rstrip("/")
        self._headers = {
            "Accept": "application/vnd.github+json",
            "Authorization": f"Bearer {token}",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "easyqc-publish-release-assets",
        }
        self._transport = transport if transport is not None else _send

    @property
    def repository(self) -> str:
        return self._repository

    def request(
        self, method: str, url: str, *, body: bytes | None = None, content_type: str | None = None
    ) -> tuple[int, object]:
        """One request; the status is returned as is, the payload parsed when it is JSON."""

        headers = dict(self._headers)
        if content_type is not None:
            headers["Content-Type"] = content_type
        try:
            status, payload = self._transport(method, url, headers, body)
        except OSError as exc:
            raise PublishError(f"cannot reach the GitHub API: {exc}") from exc
        if status >= 500:
            raise PublishError(
                f"the GitHub API answered {status} to {method} {url.split('?')[0]}"
            )
        try:
            return status, json.loads(payload) if payload else None
        except ValueError:
            return status, payload.decode("utf-8", "replace")[:300]

    def json_request(self, method: str, path: str, payload: object) -> tuple[int, object]:
        body = json.dumps(payload).encode("utf-8") if payload is not None else None
        return self.request(method, f"{self._api_url}{path}", body=body, content_type="application/json")

    def upload(self, release_id: int, asset: Asset) -> None:
        """Upload one asset to the release; the answer must describe exactly what was sent."""

        payload = asset.path.read_bytes()
        path = (
            f"/repos/{self._repository}/releases/{release_id}/assets"
            f"?name={urllib.parse.quote(asset.name)}"
        )
        status, answer = self.request(
            "POST", f"{self._uploads_url}{path}", body=payload, content_type="application/octet-stream"
        )
        if status != 201 or not isinstance(answer, dict):
            raise PublishError(f"{asset.name}: {_failed('uploading', status, answer)}")
        if answer.get("name") != asset.name:
            raise PublishError(
                f"{asset.name}: GitHub stored the upload as {answer.get('name')!r}"
            )
        if answer.get("size") != len(payload):
            raise PublishError(
                f"{asset.name}: GitHub reports size {answer.get('size')} for the uploaded "
                f"asset, {len(payload)} bytes were sent"
            )


def _failed(action: str | None, status: int, answer: object) -> str:
    """``<action> failed: HTTP <status>`` plus the message the API sent, when it sent one."""

    text = f"{action} failed: HTTP {status}" if action else f"failed: HTTP {status}"
    message = answer.get("message") if isinstance(answer, dict) else answer
    if isinstance(message, str) and message.strip():
        return f"{text}: {message.strip()[:300]}"
    return text


def find_or_create_release(github: GitHub, tag: str, notes: str) -> int:
    """The id of the release of ``tag``; a draft is made when the tag has none.

    A draft is seen by nobody until :func:`publish_release`: a release whose
    files are still being uploaded is not offered for download.
    """

    version = tag_version(tag)
    repository = github.repository
    status, found = github.json_request("GET", f"/repos/{repository}/releases/tags/{tag}", None)
    if status == 200 and isinstance(found, dict) and isinstance(found.get("id"), int):
        return found["id"]
    if status != 404:
        raise PublishError(f"fetching the release of {tag}: {_failed(None, status, found)}")
    # A draft an interrupted run left behind is not found by its tag.
    status, listed = github.json_request("GET", f"/repos/{repository}/releases?per_page=100", None)
    if status != 200 or not isinstance(listed, list):
        raise PublishError(_failed("listing the releases", status, listed))
    for item in listed:
        if isinstance(item, dict) and item.get("draft") and item.get("tag_name") == tag:
            return item["id"]
    status, created = github.json_request(
        "POST",
        f"/repos/{repository}/releases",
        {"tag_name": tag, "name": f"EasyQC {version}", "body": notes, "draft": True, "prerelease": False},
    )
    if status != 201 or not isinstance(created, dict) or not isinstance(created.get("id"), int):
        raise PublishError(_failed("creating the release", status, created))
    return created["id"]


def replace_assets(github: GitHub, release_id: int, assets: tuple[Asset, ...]) -> None:
    """Upload ``assets``, each replacing the asset of its name.  Others are left alone.

    An old one goes right before its successor is sent, so an interrupted run
    lacks one file at most.
    """

    repository = github.repository
    status, listed = github.json_request(
        "GET", f"/repos/{repository}/releases/{release_id}/assets?per_page=100", None
    )
    if status != 200 or not isinstance(listed, list):
        raise PublishError(_failed(f"listing the assets of release {release_id}", status, listed))
    wanted = {asset.name for asset in assets}
    existing = {
        item["name"]: item["id"]
        for item in listed
        if isinstance(item, dict) and item.get("name") in wanted and isinstance(item.get("id"), int)
    }
    for asset in assets:
        if asset.name in existing:
            status, answer = github.json_request(
                "DELETE", f"/repos/{repository}/releases/assets/{existing[asset.name]}", None
            )
            if status != 204:
                raise PublishError(_failed(f"removing the old {asset.name}", status, answer))
        github.upload(release_id, asset)


def publish_release(github: GitHub, release_id: int) -> None:
    """Make the release visible; one that is visible already stays as it is."""

    status, answer = github.json_request(
        "PATCH", f"/repos/{github.repository}/releases/{release_id}", {"draft": False}
    )
    if status != 200:
        raise PublishError(_failed("publishing the release", status, answer))


def publish(directory: Path, tag: str, github: GitHub) -> list[str]:
    """Check, then attach the installers, the combined checksums and the manifests; their names."""

    version = tag_version(tag)
    assets, checksums = collect_assets(directory, version)
    checksums_path = Path(directory) / CHECKSUMS_NAME
    payload = checksums.encode("utf-8")
    checksums_path.write_bytes(payload)
    installers, manifests = assets[: len(TARGETS)], assets[len(TARGETS):]
    ordered = (*installers, Asset(CHECKSUMS_NAME, checksums_path, len(payload), _sha256(payload)), *manifests)
    release_id = find_or_create_release(github, tag, release_notes(version, installers))
    replace_assets(github, release_id, ordered)
    publish_release(github, release_id)
    return [asset.name for asset in ordered]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Attach the built installers to the GitHub Release of a tag")
    parser.add_argument("--tag", required=True, help="the release tag that was pushed, e.g. v1.4.1")
    parser.add_argument("--directory", required=True, type=Path, help="one sub-directory per target with what a build job uploaded")
    parser.add_argument("--repository", default=os.environ.get("GITHUB_REPOSITORY"), help="OWNER/NAME; defaults to GITHUB_REPOSITORY")
    parser.add_argument("--api-url", default=API_URL)
    parser.add_argument("--uploads-url", default=UPLOADS_URL)
    args = parser.parse_args(argv)

    token = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN")
    try:
        if not args.repository:
            raise PublishError("--repository or GITHUB_REPOSITORY is required")
        if not token:
            raise PublishError("GH_TOKEN or GITHUB_TOKEN is required")
        names = publish(
            args.directory, args.tag,
            GitHub(args.repository, token, api_url=args.api_url, uploads_url=args.uploads_url),
        )
    except PublishError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    for name in names:
        print(f"uploaded {name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
