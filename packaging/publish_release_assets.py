"""Attach what the installer workflow built to a GitHub Release.

Runs in the installer workflow (``.github/workflows/native-installers.yml``)
once every platform has built, on one of two channels:

* a pushed release tag ``vX.Y.Z`` gets the release of that tag — created when
  the tag has none — with every portable archive, every installer, the
  combined ``SHA256SUMS`` and the manifests;
* a manual run publishes to the rolling ``latest-build`` pre-release: its text
  is rewritten, its assets are replaced, and the ``latest-build`` tag is moved
  to the commit that was built.

The manual sends users to the Releases page; the workflow itself only keeps
run artifacts, which expire.  Everything is checked before anything is sent:
each installer against the checksum and the manifest built with it, each
portable archive against its own.  Fail loud: a missing file, one that no
longer matches, an unexpected answer from the API or an upload whose reported
size differs stops with a non-zero status.  The token travels in the
Authorization header and is never printed.

The text the script writes sits between two HTML comments, so that what the
owner wrote by hand is kept: only that block is replaced; a release without
the block gets it appended.

    python packaging/publish_release_assets.py --tag v1.4.1 --directory release
    python packaging/publish_release_assets.py --tag latest-build \
        --commit 0123456789abcdef0123456789abcdef01234567 --directory release

The repository comes from ``GITHUB_REPOSITORY`` and the token from ``GH_TOKEN``
or ``GITHUB_TOKEN``, as GitHub Actions sets them.
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import sys
from typing import Callable
import urllib.error
import urllib.parse
import urllib.request

PROJECT_ROOT = Path(__file__).resolve().parents[1]
from build_native_installer import (  # noqa: E402
    NativeInstallerError,
    normalize_version,
    read_product_version,
)
from build_portable_archive import archive_name  # noqa: E402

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


@dataclass(frozen=True)
class Row:
    """One row of the workflow's build matrix, and what that row yields.

    ``key`` names the row: its run artifact, and the directory the publish
    job downloads it to.  A row may build an installer, a portable archive or
    both; the labels are what the release says for each.
    """

    key: str
    target: str
    installer_label: str | None = None
    archive_label: str | None = None
    variant: str | None = None

    def installer(self, version: str) -> str | None:
        if self.installer_label is None:
            return None
        return installer_name(version, self.target)

    def archive(self, version: str) -> str | None:
        if self.archive_label is None:
            return None
        return archive_name(version, self.target, self.variant)


ROWS: tuple[Row, ...] = (
    Row(
        key="linux-x86_64-ubuntu-22.04",
        target="linux-x86_64",
        installer_label=PLATFORM_LABEL["linux-x86_64"],
        archive_label="Ubuntu 22.04（x86_64）",
        variant="ubuntu-22.04",
    ),
    Row(
        key="linux-x86_64-ubuntu-24.04",
        target="linux-x86_64",
        archive_label="Ubuntu 24.04（x86_64）",
        variant="ubuntu-24.04",
    ),
    Row(
        key="windows-x86_64",
        target="windows-x86_64",
        installer_label=PLATFORM_LABEL["windows-x86_64"],
        archive_label="Windows 11（x86_64）",
    ),
    Row(
        key="macos-arm64",
        target="macos-arm64",
        installer_label=PLATFORM_LABEL["macos-arm64"],
        archive_label="macOS 13 及以上（Apple 芯片）",
    ),
    Row(
        key="macos-x86_64",
        target="macos-x86_64",
        archive_label="macOS 13 及以上（Intel 芯片）",
    ),
)
# The rows that build each kind of product, in the order the release lists them.
ARCHIVE_ROWS: tuple[Row, ...] = tuple(row for row in ROWS if row.archive_label is not None)
INSTALLER_ROWS: tuple[Row, ...] = tuple(row for row in ROWS if row.installer_label is not None)
TARGETS: tuple[str, ...] = tuple(dict.fromkeys(row.target for row in INSTALLER_ROWS))
# The row that also makes the test kit (release_test/build_kit.py).
KIT_ROW = "linux-x86_64-ubuntu-22.04"
CHECKSUMS_NAME = "SHA256SUMS"
LATEST_TAG = "latest-build"
NOTES_START = "<!-- easyqc:assets:start -->"
NOTES_END = "<!-- easyqc:assets:end -->"
API_URL = "https://api.github.com"
UPLOADS_URL = "https://uploads.github.com"
_COMMIT = re.compile(r"^[0-9a-f]{40}$")

# (method, url, headers, body) -> (status, payload); the default sends it.
Transport = Callable[[str, str, dict, "bytes | None"], "tuple[int, bytes]"]


class PublishError(RuntimeError):
    """Nothing was published; the message says why and never holds the token."""


@dataclass(frozen=True)
class Asset:
    """One file to attach: its name in the release, where it is, and what it must weigh."""

    name: str
    path: Path
    size: int
    sha256: str


@dataclass(frozen=True)
class Collected:
    """What the build jobs left, each file checked against what was built with it."""

    archives: tuple[Asset, ...]
    installers: tuple[Asset, ...]
    test_kit: Asset
    manifests: tuple[Asset, ...]  # the manifests, each under a name of its own
    checksums: str  # the combined SHA256SUMS: archives, installers, test kit


def kit_name(version: str) -> str:
    return f"EasyQC-{version}-test-kit.zip"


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


def channel_of(tag: str) -> str:
    """``"release"`` for a version tag, ``"latest"`` for the rolling one; anything else is refused."""

    if tag == LATEST_TAG:
        return "latest"
    tag_version(tag)
    return "release"


def _sha256(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def _file_with_checksum(key: str, name: str, below: Path) -> Asset:
    """The one ``name`` below ``below``, matching the checksum built with it."""

    found = sorted(below.rglob(name)) if below.is_dir() else []
    if len(found) != 1:
        raise PublishError(f"{key}: expected one {name} below {below}, found {len(found)}")
    path = found[0]
    payload = path.read_bytes()
    digest = _sha256(payload)
    checksums = path.parent / CHECKSUMS_NAME
    recorded = checksums.read_text(encoding="utf-8") if checksums.is_file() else ""
    if f"{digest}  {name}" not in recorded.splitlines():
        raise PublishError(
            f"{key}: {name} does not match its {CHECKSUMS_NAME} ({digest[:12]}…)"
        )
    return Asset(name, path, len(payload), digest)


def _checked_file(
    key: str, name: str, below: Path, manifest_name: str, expected: dict[str, object]
) -> tuple[Asset, Path]:
    """``_file_with_checksum`` that also matches the manifest built with it."""

    asset = _file_with_checksum(key, name, below)
    manifest_path = asset.path.parent / manifest_name
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise PublishError(
            f"{key}: cannot read {manifest_name} built with {name}: {exc}"
        ) from exc
    if not isinstance(manifest, dict):
        raise PublishError(f"{key}: {manifest_name} is not a JSON object")
    wanted = dict(expected, artifact=name, sha256=asset.sha256, size_bytes=asset.size)
    wrong = sorted(field for field, value in wanted.items() if manifest.get(field) != value)
    if wrong:
        raise PublishError(
            f"{key}: {manifest_name} disagrees with {name} on {', '.join(wrong)}"
        )
    return asset, manifest_path


def _manifest_asset(upload_name: str, manifest_path: Path) -> Asset:
    payload = manifest_path.read_bytes()
    return Asset(upload_name, manifest_path, len(payload), _sha256(payload))


def collect_assets(directory: Path, version: str) -> Collected:
    """What every row left below ``directory/<row>``, each file checked.

    Each file must be there exactly once, must match the ``SHA256SUMS`` built
    with it, and its manifest must describe that very file.  The manifests
    share their file names, so each is given one of its own.  The combined
    checksums list the archives, the installers, then the example projects and
    the test kit, which have a checksum but no manifest.
    """

    directory = Path(directory)
    archives: list[tuple[Row, Asset, Path]] = []
    installers: list[tuple[Row, Asset, Path]] = []
    for row in ROWS:
        below = directory / row.key
        wanted = row.archive(version)
        if wanted is not None:
            asset, manifest_path = _checked_file(
                row.key,
                wanted,
                below,
                "portable-manifest.json",
                {
                    "schema": "easyqc-portable-archive-v1",
                    "version": version,
                    "target": row.target,
                    "variant": row.variant,
                },
            )
            archives.append((row, asset, manifest_path))
        wanted = row.installer(version)
        if wanted is not None:
            asset, manifest_path = _checked_file(
                row.key,
                wanted,
                below,
                "artifact-manifest.json",
                {"version": version, "target": row.target},
            )
            installers.append((row, asset, manifest_path))

    test_kit = _file_with_checksum(KIT_ROW, kit_name(version), directory / KIT_ROW)
    lines = [
        f"{asset.sha256}  {asset.name}"
        for asset in (*(asset for _row, asset, _path in (*archives, *installers)), test_kit)
    ]
    manifests = [
        _manifest_asset(f"EasyQC-{version}-{row.key}.portable-manifest.json", path)
        for row, _asset, path in archives
    ] + [
        _manifest_asset(f"EasyQC-{version}-{row.key}.manifest.json", path)
        for row, _asset, path in installers
    ]
    return Collected(
        tuple(asset for _row, asset, _path in archives),
        tuple(asset for _row, asset, _path in installers),
        test_kit,
        tuple(manifests),
        "\n".join(lines) + "\n",
    )


# ---- the text of the release --------------------------------------------------


def latest_title(version: str, commit: str, built_at: str) -> str:
    return f"EasyQC 最新构建（{version}，{commit[:7]}，{built_at}）"


def release_notes(
    collected: Collected,
    *,
    version: str,
    channel: str,
    commit: str | None = None,
    built_at: str | None = None,
) -> str:
    """The block the script owns: what to download for each system and how to check it."""

    lines: list[str] = []
    if channel == "latest":
        lines += [
            f"> 开发中的最新构建，不是正式版。版本 {version}，提交 `{commit[:7]}`，"
            f"构建于 {built_at}。",
            "",
        ]
    lines += ["## 下载", "", "**开箱即用**（解压即用，不需要管理员权限）："]
    lines += [
        f"- {row.archive_label}：{asset.name}"
        for row, asset in zip(ARCHIVE_ROWS, collected.archives)
    ]
    lines += ["", "**安装包**（未经开发者签名；首次打开的方法见用户手册 10.2 节）："]
    lines += [
        f"- {row.installer_label}：{asset.name}"
        for row, asset in zip(INSTALLER_ROWS, collected.installers)
    ]
    lines += [
        "",
        f"**给测试者**：{collected.test_kit.name}，在真实的电脑上测试这个版本用。",
        "",
        "核对下载是否完整：`sha256sum --check SHA256SUMS`"
        "（macOS 为 `shasum -a 256 -c SHA256SUMS`）；"
        "只下载了其中一个文件时，核对 `SHA256SUMS` 里对应的那一行。",
        "",
        "每个安装包和压缩包的 `*.manifest.json` 记录它的校验和、大小和构建它的提交。",
    ]
    return "\n".join([NOTES_START, *lines, NOTES_END]) + "\n"


def merge_notes(existing: str | None, block: str) -> str:
    """The release text with ``block`` in place of the block the script owns.

    Text outside the markers is the owner's and stays as it is.  A release
    that has no block yet gets this one appended.
    """

    text = existing or ""
    has_start, has_end = NOTES_START in text, NOTES_END in text
    if has_start != has_end:
        raise PublishError("the release text holds only one of the two easyqc:assets markers")
    if has_start:
        head, rest = text.split(NOTES_START, 1)
        _, tail = rest.split(NOTES_END, 1)
        return head + block.rstrip("\n") + tail
    text = text.rstrip("\n")
    return f"{text}\n\n{block}" if text else block


# ---- GitHub -------------------------------------------------------------------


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


def find_release(github: GitHub, tag: str) -> dict | None:
    """The release of ``tag`` — its id, name, text and state — or ``None`` when the tag has none."""

    status, found = github.json_request(
        "GET", f"/repos/{github.repository}/releases/tags/{tag}", None
    )
    if status == 200 and isinstance(found, dict) and isinstance(found.get("id"), int):
        return found
    if status != 404:
        raise PublishError(f"fetching the release of {tag}: {_failed(None, status, found)}")
    # A draft an interrupted run left behind is not found by its tag.
    status, listed = github.json_request(
        "GET", f"/repos/{github.repository}/releases?per_page=100", None
    )
    if status != 200 or not isinstance(listed, list):
        raise PublishError(_failed("listing the releases", status, listed))
    for item in listed:
        if (
            isinstance(item, dict) and item.get("draft") and item.get("tag_name") == tag
            and isinstance(item.get("id"), int)
        ):
            return item
    return None


def create_release(github: GitHub, payload: dict) -> int:
    """Create the release ``payload`` describes; the answer must name it."""

    status, created = github.json_request("POST", f"/repos/{github.repository}/releases", payload)
    if status != 201 or not isinstance(created, dict) or not isinstance(created.get("id"), int):
        raise PublishError(_failed("creating the release", status, created))
    return created["id"]


def update_release(github: GitHub, release_id: int, changes: dict) -> None:
    """Change the name, the text or the pre-release flag of one release."""

    status, answer = github.json_request("PATCH", f"/repos/{github.repository}/releases/{release_id}", changes)
    if status != 200 or not isinstance(answer, dict):
        raise PublishError(_failed(f"updating the release {release_id}", status, answer))


def point_tag(github: GitHub, tag: str, commit: str) -> None:
    """Make the lightweight tag ``tag`` name ``commit``, creating it or moving it."""

    repository = github.repository
    status, found = github.json_request("GET", f"/repos/{repository}/git/ref/tags/{tag}", None)
    if status == 200 and isinstance(found, dict):
        target = found.get("object")
        if isinstance(target, dict) and target.get("sha") == commit:
            return
        status, answer = github.json_request(
            "PATCH",
            f"/repos/{repository}/git/refs/tags/{tag}",
            {"sha": commit, "force": True},
        )
        if status != 200:
            raise PublishError(_failed(f"moving the tag {tag}", status, answer))
        return
    if status != 404:
        raise PublishError(f"fetching the tag {tag}: {_failed(None, status, found)}")
    status, answer = github.json_request(
        "POST",
        f"/repos/{repository}/git/refs",
        {"ref": f"refs/tags/{tag}", "sha": commit},
    )
    if status != 201:
        raise PublishError(_failed(f"creating the tag {tag}", status, answer))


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


# ---- publishing ---------------------------------------------------------------


def publish(
    directory: Path,
    tag: str,
    github: GitHub,
    *,
    commit: str | None = None,
    built_at: str | None = None,
) -> list[str]:
    """Check everything, then attach it to the release of ``tag``; the names of what was sent.

    A release made here is a draft, which nobody else sees, until all its files
    are there.
    """

    channel = channel_of(tag)
    if channel == "release":
        version = tag_version(tag)
    else:
        version = read_product_version(PROJECT_ROOT)
        if commit is None or _COMMIT.fullmatch(commit) is None:
            raise PublishError(
                f"publishing {LATEST_TAG} needs --commit with the 40-character SHA that was built"
            )
    if built_at is None:
        built_at = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")

    collected = collect_assets(directory, version)
    checksums_path = Path(directory) / CHECKSUMS_NAME
    payload = collected.checksums.encode("utf-8")
    checksums_path.write_bytes(payload)
    ordered = (
        *collected.archives,
        *collected.installers,
        collected.test_kit,
        Asset(CHECKSUMS_NAME, checksums_path, len(payload), _sha256(payload)),
        *collected.manifests,
    )
    notes = release_notes(
        collected, version=version, channel=channel, commit=commit, built_at=built_at
    )

    if channel == "latest":
        point_tag(github, tag, commit)
    release = find_release(github, tag)
    draft = release is None or bool(release.get("draft"))
    if release is None:
        release_id = create_release(
            github,
            {
                "tag_name": tag,
                "name": (
                    f"EasyQC {version}"
                    if channel == "release"
                    else latest_title(version, commit, built_at)
                ),
                "body": notes,
                "draft": True,
                "prerelease": channel == "latest",
                **({"target_commitish": commit} if channel == "latest" else {}),
            },
        )
    else:
        changes: dict = {}
        body = merge_notes(release.get("body"), notes)
        if body != release.get("body"):
            changes["body"] = body
        if channel == "latest":
            name = latest_title(version, commit, built_at)
            if release.get("name") != name:
                changes["name"] = name
            if release.get("prerelease") is not True:
                changes["prerelease"] = True
        if changes:
            update_release(github, release["id"], changes)
        release_id = release["id"]
    replace_assets(github, release_id, ordered)
    if draft:
        update_release(github, release_id, {"draft": False})
    return [asset.name for asset in ordered]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Attach what the installer workflow built to a GitHub Release"
    )
    parser.add_argument(
        "--tag",
        required=True,
        help="the release tag that was pushed, e.g. v1.4.1; or latest-build for a manual run",
    )
    parser.add_argument(
        "--commit",
        help="for latest-build: the 40-character SHA that was built, which the tag is moved to",
    )
    parser.add_argument("--directory", required=True, type=Path, help="one sub-directory per build row with what a build job uploaded")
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
            args.directory,
            args.tag,
            GitHub(args.repository, token, api_url=args.api_url, uploads_url=args.uploads_url),
            commit=args.commit,
        )
    except PublishError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    for name in names:
        print(f"uploaded {name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
