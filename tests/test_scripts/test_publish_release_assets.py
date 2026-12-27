"""Attaching what the installer workflow built to a GitHub Release.

The manual says the program is published on the Releases page.  The publisher
runs in the installer workflow once every platform has built: it checks every
downloaded archive and installer against the checksum and the manifest built
with it, finds or creates the release, replaces same-named assets and uploads.
A pushed version tag gets the release of that tag; a manual run goes to the
rolling ``latest-build`` pre-release, whose tag is moved to the commit that
was built.  The text the script writes sits between two markers, so what the
owner wrote by hand survives every publish.
"""

from __future__ import annotations

from contextlib import contextmanager
import hashlib
import http.server
import json
from pathlib import Path
import threading
import urllib.parse

import pytest

import publish_release_assets as publisher

VERSION = "1.4.1"
TAG = f"v{VERSION}"
LATEST = "latest-build"
COMMIT = "c" * 40
BUILT_AT = "2026-12-23 08:00 UTC"
REPOSITORY = "example/easyqc"
TOKEN = "ghs_" + "t" * 36
RealGitHub = publisher.GitHub  # taken before a test replaces publisher.GitHub
NAMES = {target: publisher.installer_name(VERSION, target) for target in publisher.TARGETS}
PORTABLE_NAMES = {row.key: row.archive(VERSION) for row in publisher.ARCHIVE_ROWS}
MANIFEST_NAMES = (
    [f"EasyQC-{VERSION}-{row.key}.portable-manifest.json" for row in publisher.ARCHIVE_ROWS]
    + [f"EasyQC-{VERSION}-{row.key}.manifest.json" for row in publisher.INSTALLER_ROWS]
)
KIT_NAME = f"EasyQC-{VERSION}-test-kit.zip"
EVERYTHING = [
    *PORTABLE_NAMES.values(), *NAMES.values(), KIT_NAME, "SHA256SUMS", *MANIFEST_NAMES,
]


def _payload(key: str) -> bytes:
    return bytes(range(256)) * (17 + len(key)) + key.encode()


def _write_release_tree(
    root: Path,
    version: str = VERSION,
    *,
    corrupt: str | None = None,
    omit: str | None = None,
) -> Path:
    """What the build jobs leave behind: one directory per row of the matrix."""

    def leave(
        key: str, directory: Path, name: str, data: bytes, manifest_name: str, manifest: dict
    ) -> None:
        # A row's installer and its portable/ folder come in the same run artifact.
        directory.mkdir(parents=True, exist_ok=True)
        (directory / name).write_bytes(data)
        digest = hashlib.sha256(data).hexdigest()
        (directory / "SHA256SUMS").write_text(f"{digest}  {name}\n", encoding="utf-8")
        (directory / manifest_name).write_text(
            json.dumps(
                {
                    **manifest,
                    "artifact": name,
                    "sha256": digest,
                    "size_bytes": len(data),
                }
            ),
            encoding="utf-8",
        )
        if key == corrupt:
            (directory / name).write_bytes(data + b"x")

    for key, name in PORTABLE_NAMES.items():
        if key == omit:
            continue
        row = next(row for row in publisher.ARCHIVE_ROWS if row.key == key)
        data = _payload(key)
        leave(
            key,
            root / "release" / key / f"EasyQC-{version}-{key}-1" / "portable",
            name,
            data,
            "portable-manifest.json",
            {
                "schema": "easyqc-portable-archive-v1", "product": "EasyQC",
                "source_revision": "a" * 40, "signed": False,
                "target": row.target, "variant": row.variant, "version": version,
            },
        )
    for row in publisher.INSTALLER_ROWS:
        if row.key == omit:
            continue
        data = _payload(row.key)
        leave(
            row.key,
            root / "release" / row.key / f"EasyQC-{version}-{row.key}-1",
            row.installer(version),
            data,
            "artifact-manifest.json",
            {
                "product": "EasyQC",
                "schema": "easyqc-native-artifact-v1",
                "signed": False, "source_revision": "a" * 40,
                "target": row.target, "version": version,
            },
        )
    # One row also makes the test kit.
    kit = root / "release" / publisher.KIT_ROW / f"EasyQC-{version}-{publisher.KIT_ROW}-1" / "kit"
    kit.mkdir(parents=True, exist_ok=True)
    (kit / KIT_NAME).write_bytes(_payload(KIT_NAME))
    digest = hashlib.sha256(_payload(KIT_NAME)).hexdigest()
    (kit / "SHA256SUMS").write_text(f"{digest}  {KIT_NAME}\n", encoding="utf-8")
    return root / "release"


class _FakeApi:
    """Answers the endpoints the publisher uses the way the GitHub API does.

    Used directly as the transport of the tests, and behind a local HTTP server
    by the test that exercises the real request path.
    """

    def __init__(
        self,
        *,
        existing_assets: tuple[str, ...] = (),
        release_exists: bool | None = None,
        existing_body: str | None = None,
        create_status: int = 201,
        upload_status: int = 201,
        reported_size_delta: int = 0,
    ) -> None:
        self.release_id = 4242
        self.release_exists = bool(existing_assets) if release_exists is None else release_exists
        self.release_name: str | None = None
        self.release_body = existing_body
        self.release_prerelease = False
        self.draft = False
        self.create_status = create_status
        self.upload_status = upload_status
        self.reported_size_delta = reported_size_delta
        self.next_asset_id = 900
        self.assets: dict[int, tuple[str, bytes]] = {}
        for name in existing_assets:
            self.next_asset_id += 1
            self.assets[self.next_asset_id] = (name, b"old")
        self.tags: dict[str, str] = {}
        self.log: list[tuple[str, str, dict, bytes | None]] = []

    def __call__(self, method: str, url: str, headers: dict, body: bytes | None):
        return self.answer(method, url, headers, body)

    def answer(self, method: str, url: str, headers: dict, body: bytes | None) -> tuple[int, bytes]:
        # Recorded here, so that requests arriving over the local HTTP server are kept too.
        self.log.append((method, url, dict(headers), body))
        marker = "/repos/"
        if marker not in url:
            return 404, b'{"message": "Not Found"}'
        _prefix, rest = url.split(marker, 1)
        path, _, query = rest.partition("?")
        parts = [urllib.parse.unquote(part) for part in path.split("/")]
        # OWNER/NAME is two path segments: [owner, name, ...]
        if len(parts) < 3 or "/".join(parts[:2]) != REPOSITORY:
            return 404, b'{"message": "Not Found"}'
        if parts[2] == "git":
            return self._git(method, parts[3:], body)
        if parts[2] != "releases":
            return 404, b'{"message": "Not Found"}'
        return self._releases(method, parts[3:], query, body, _prefix)

    def _git(self, method: str, tail: list[str], body: bytes | None) -> tuple[int, bytes]:
        if method == "GET" and tail[:2] == ["ref", "tags"]:
            tag = "/".join(tail[2:])
            if tag in self.tags:
                return 200, json.dumps(
                    {"ref": f"refs/tags/{tag}", "object": {"sha": self.tags[tag], "type": "commit"}}
                ).encode()
            return 404, b'{"message": "Not Found"}'
        if method == "POST" and tail == ["refs"]:
            payload = json.loads(body or b"{}")
            tag = payload["ref"].removeprefix("refs/tags/")
            if tag in self.tags:
                return 422, b'{"message": "Reference already exists"}'
            self.tags[tag] = payload["sha"]
            return 201, json.dumps({"ref": payload["ref"]}).encode()
        if method == "PATCH" and tail[:2] == ["refs", "tags"]:
            tag = "/".join(tail[2:])
            if tag not in self.tags:
                return 422, b'{"message": "Reference does not exist"}'
            self.tags[tag] = json.loads(body or b"{}")["sha"]
            return 200, json.dumps({"ref": f"refs/tags/{tag}"}).encode()
        return 404, b'{"message": "Not Found"}'

    def _releases(
        self, method: str, tail: list[str], query: str, body: bytes | None, prefix: str
    ) -> tuple[int, bytes]:
        if method == "GET" and tail[:1] == ["tags"]:
            if self.release_exists and not self.draft:
                return 200, json.dumps(
                    {
                        "id": self.release_id, "tag_name": tail[1], "name": self.release_name,
                        "body": self.release_body, "prerelease": self.release_prerelease,
                    }
                ).encode()
            return 404, b'{"message": "Not Found"}'
        if method == "GET" and tail == []:
            listed = [
                {
                    "id": self.release_id, "tag_name": TAG, "name": self.release_name,
                    "body": self.release_body, "prerelease": self.release_prerelease,
                    "draft": self.draft,
                }
            ]
            return 200, json.dumps(listed if self.release_exists else []).encode()
        if method == "POST" and tail == []:
            if self.release_exists:
                return 422, b'{"message": "Validation Failed"}'
            if self.create_status != 201:
                return self.create_status, b'{"message": "Resource not accessible by integration"}'
            created = json.loads(body or b"{}")
            self.release_exists = True
            self.release_name = created.get("name")
            self.release_body = created.get("body")
            self.release_prerelease = bool(created.get("prerelease"))
            self.draft = bool(created.get("draft"))
            return self.create_status, json.dumps({"id": self.release_id, **created}).encode()
        if method == "PATCH" and tail == [str(self.release_id)]:
            changes = json.loads(body or b"{}")
            self.release_name = changes.get("name", self.release_name)
            self.release_body = changes.get("body", self.release_body)
            self.release_prerelease = bool(changes.get("prerelease", self.release_prerelease))
            self.draft = bool(changes.get("draft", self.draft))
            return 200, json.dumps({"id": self.release_id, **changes}).encode()
        # DELETE /repos/OWNER/NAME/releases/assets/{asset_id} names no release.
        if method == "DELETE" and len(tail) == 2 and tail[0] == "assets":
            if self.assets.pop(int(tail[1]), None) is None:
                return 404, b'{"message": "Not Found"}'
            return 204, b""
        if tail[:1] != [str(self.release_id)]:
            return 404, b'{"message": "Not Found"}'
        tail = tail[1:]
        if method == "GET" and tail == ["assets"]:
            listed = [
                {"id": number, "name": name, "size": len(payload)}
                for number, (name, payload) in self.assets.items()
            ]
            return 200, json.dumps(listed).encode()
        if method == "POST" and tail == ["assets"]:
            if not prefix.endswith("/uploads"):
                return 404, b'{"message": "Not Found"}'
            name = urllib.parse.parse_qs(query)["name"][0]
            self.next_asset_id += 1
            self.assets[self.next_asset_id] = (name, body or b"")
            return self.upload_status, json.dumps(
                {
                    "id": self.next_asset_id, "name": name,
                    "size": len(body or b"") + self.reported_size_delta,
                }
            ).encode()
        return 404, b'{"message": "Not Found"}'

    def names(self) -> list[str]:
        return [name for name, _ in self.assets.values()]

    def requests(self, method: str, ending: str) -> list[bytes | None]:
        """The bodies of the requests of one method whose URL ends with ``ending``."""
        return [body for sent, url, _headers, body in self.log if sent == method and url.endswith(ending)]

    @contextmanager
    def serve(self):
        """A local HTTP server in front of this API; yields (api_url, uploads_url)."""
        api = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def _handle(self, method: str) -> None:
                length = int(self.headers.get("Content-Length") or 0)
                body = self.rfile.read(length) if length else None
                status, payload = api.answer(method, self.path, self.headers, body)
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)

            def do_GET(self) -> None:
                self._handle("GET")

            def do_POST(self) -> None:
                self._handle("POST")

            def do_PATCH(self) -> None:
                self._handle("PATCH")

            def do_DELETE(self) -> None:
                self._handle("DELETE")

            def log_message(self, *args: object) -> None:
                pass

        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_address[1]}/api", (
                f"http://127.0.0.1:{server.server_address[1]}/uploads"
            )
        finally:
            server.shutdown()
            server.server_close()


def _github(api: _FakeApi, **urls) -> publisher.GitHub:
    return RealGitHub(
        REPOSITORY, TOKEN,
        api_url=urls.get("api_url", "https://uploads.github.invalid/api"),
        uploads_url=urls.get("uploads_url", "https://uploads.github.invalid/uploads"),
        transport=api,
    )


@pytest.fixture
def product_version(monkeypatch: pytest.MonkeyPatch) -> None:
    """The latest build takes its version from easyqc.py; here that is the tests' version."""

    monkeypatch.setattr(publisher, "read_product_version", lambda root: VERSION)


# ---- an interrupted run -------------------------------------------------------


def test_a_release_is_shown_only_when_all_its_files_are_there(tmp_path: Path) -> None:
    directory = _write_release_tree(tmp_path)
    api = _FakeApi(upload_status=500)
    with pytest.raises(publisher.PublishError):
        publisher.publish(directory, TAG, _github(api))
    assert api.draft is True

    # The next run finds the draft, goes on with it and shows it.
    api.upload_status = 201
    api.assets.clear()
    assert publisher.publish(directory, TAG, _github(api)) == api.names()
    assert api.draft is False
    assert len(api.requests("POST", "/releases")) == 1


def test_an_interrupted_replacement_lacks_one_file_at_most(tmp_path: Path) -> None:
    directory = _write_release_tree(tmp_path)
    names = publisher.publish(directory, TAG, _github(_FakeApi()))
    api = _FakeApi(existing_assets=tuple(names))
    sent = []

    def fails_on_the_second(method, url, headers, body):
        if method == "POST" and "/assets?" in url:
            sent.append(url)
            if len(sent) == 2:
                return 502, b"{}"
        return api(method, url, headers, body)

    with pytest.raises(publisher.PublishError):
        publisher.publish(directory, TAG, _github(fails_on_the_second))
    assert len(set(names) - set(api.names())) == 1


# ---- what is published --------------------------------------------------------


def test_every_file_is_checked_against_the_checksum_and_manifest_built_with_it(tmp_path: Path) -> None:
    directory = _write_release_tree(tmp_path)

    collected = publisher.collect_assets(directory, VERSION)

    assert [asset.name for asset in collected.archives] == list(PORTABLE_NAMES.values())
    assert [asset.name for asset in collected.installers] == list(NAMES.values())
    assert collected.test_kit.name == KIT_NAME
    built = (*collected.archives, *collected.installers, collected.test_kit)
    assert collected.checksums == "".join(f"{asset.sha256}  {asset.name}\n" for asset in built)
    for asset in built:
        assert hashlib.sha256(asset.path.read_bytes()).hexdigest() == asset.sha256
    # The manifests share their file names: each is published under one of its own.
    assert [asset.name for asset in collected.manifests] == MANIFEST_NAMES
    for asset in collected.manifests:
        assert asset.path.is_file()


def test_a_row_without_its_portable_archive_stops_the_publish(tmp_path: Path) -> None:
    directory = _write_release_tree(tmp_path, omit="macos-arm64")

    with pytest.raises(publisher.PublishError, match=r"macos-arm64: expected one .*\.zip"):
        publisher.collect_assets(directory, VERSION)


def test_a_platform_without_its_installer_stops_the_publish(tmp_path: Path) -> None:
    directory = _write_release_tree(tmp_path)
    for installer in directory.rglob(NAMES["windows-x86_64"]):
        installer.unlink()

    with pytest.raises(publisher.PublishError, match="windows-x86_64-setup.exe"):
        publisher.collect_assets(directory, VERSION)


def test_a_download_that_no_longer_matches_its_checksum_stops_the_publish(tmp_path: Path) -> None:
    directory = _write_release_tree(tmp_path, corrupt="linux-x86_64-ubuntu-22.04")

    with pytest.raises(publisher.PublishError, match=r"linux-x86_64-ubuntu-22\.04.*\.zip.*SHA256SUMS"):
        publisher.collect_assets(directory, VERSION)


def test_a_test_kit_that_is_missing_or_damaged_stops_the_publish(tmp_path: Path) -> None:
    directory = _write_release_tree(tmp_path)
    kit = next(directory.rglob(KIT_NAME))
    kit.write_bytes(b"damaged")
    with pytest.raises(publisher.PublishError, match="test-kit.*SHA256SUMS"):
        publisher.collect_assets(directory, VERSION)
    kit.unlink()
    with pytest.raises(publisher.PublishError, match="expected one .*test-kit"):
        publisher.collect_assets(directory, VERSION)


def test_a_manifest_that_describes_another_file_stops_the_publish(tmp_path: Path) -> None:
    directory = _write_release_tree(tmp_path)
    manifest_path = next((directory / "windows-x86_64").rglob("artifact-manifest.json"))
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["version"] = "0.0.1"
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

    with pytest.raises(publisher.PublishError, match="windows-x86_64.*disagrees.*version"):
        publisher.collect_assets(directory, VERSION)


def test_a_tag_that_is_not_a_version_is_refused() -> None:
    assert publisher.tag_version("v1.4.1") == "1.4.1"
    for tag in ("1.4.1", "v1.x", "release-1", "v1.4.1-"):
        with pytest.raises(publisher.PublishError, match=tag):
            publisher.tag_version(tag)


def test_only_a_version_tag_or_the_latest_build_names_a_channel() -> None:
    assert publisher.channel_of(TAG) == "release"
    assert publisher.channel_of(LATEST) == "latest"
    for tag in ("experiment", "latest", "v1.x"):
        with pytest.raises(publisher.PublishError, match=tag):
            publisher.channel_of(tag)


# ---- the release of a version tag ---------------------------------------------


def test_the_release_is_created_when_the_tag_has_none(tmp_path: Path) -> None:
    directory = _write_release_tree(tmp_path)
    api = _FakeApi()

    names = publisher.publish(directory, TAG, _github(api))

    assert names == EVERYTHING
    assert api.names() == names
    assert [entry[:2] for entry in api.log[:3]] == [
        ("GET", f"https://uploads.github.invalid/api/repos/{REPOSITORY}/releases/tags/{TAG}"),
        ("GET", f"https://uploads.github.invalid/api/repos/{REPOSITORY}/releases?per_page=100"),
        ("POST", f"https://uploads.github.invalid/api/repos/{REPOSITORY}/releases"),
    ]
    created = json.loads(api.log[2][3] or b"{}")
    assert created["tag_name"] == TAG and created["name"] == f"EasyQC {VERSION}"
    # Nobody is offered a release whose files are still on their way.
    assert created["draft"] is True and created["prerelease"] is False
    assert api.log[-1][0] == "PATCH" and api.draft is False
    assert "target_commitish" not in created
    assert f"EasyQC-{VERSION}-macos-arm64.dmg" in created["body"]
    assert "开箱即用" in created["body"] and "不需要管理员权限" in created["body"]
    assert created["body"].startswith(publisher.NOTES_START)
    uploads = [entry for entry in api.log if entry[0] == "POST" and "/assets?" in entry[1]]
    assert all(entry[1].startswith(f"https://uploads.github.invalid/uploads/repos/{REPOSITORY}/releases/4242/assets?name=") for entry in uploads)
    assert all(entry[2]["Content-Type"] == "application/octet-stream" for entry in uploads)
    first_archive = (
        directory / "linux-x86_64-ubuntu-22.04" / f"EasyQC-{VERSION}-linux-x86_64-ubuntu-22.04-1"
        / "portable" / PORTABLE_NAMES["linux-x86_64-ubuntu-22.04"]
    )
    uploaded = {name: payload for name, payload in api.assets.values()}
    assert uploaded[first_archive.name] == first_archive.read_bytes()
    # The row's installer travels in the same run artifact as its archive.
    assert uploaded[NAMES["linux-x86_64"]] == (
        directory / "linux-x86_64-ubuntu-22.04" / f"EasyQC-{VERSION}-linux-x86_64-ubuntu-22.04-1"
        / NAMES["linux-x86_64"]
    ).read_bytes()
    assert uploaded["SHA256SUMS"] == (directory / "SHA256SUMS").read_bytes()
    assert [name for name, _payload in api.assets.values()] == names


def test_an_existing_release_gets_the_download_block_appended_and_the_same_named_assets_replaced(
    tmp_path: Path,
) -> None:
    directory = _write_release_tree(tmp_path)
    api = _FakeApi(
        release_exists=True,
        existing_body="这次修了导出表格的问题。",
        existing_assets=(NAMES["linux-x86_64"], "NOTES.txt"),
    )

    publisher.publish(directory, TAG, _github(api))

    assert not any(entry[0] == "POST" and entry[1].endswith("/releases") for entry in api.log)
    changes = json.loads(api.requests("PATCH", "/releases/4242")[0])
    assert list(changes) == ["body"]
    # What the owner wrote stays first; the block follows it once.
    assert changes["body"].startswith("这次修了导出表格的问题。\n\n" + publisher.NOTES_START)
    assert changes["body"].endswith(publisher.NOTES_END + "\n")
    assert changes["body"].count(publisher.NOTES_START) == 1
    deletes = [entry for entry in api.log if entry[0] == "DELETE"]
    assert [entry[1].rsplit("/", 1)[1] for entry in deletes] == ["901"]
    assert "NOTES.txt" in api.names()
    assert api.names().count(NAMES["linux-x86_64"]) == 1


def test_only_the_block_the_script_owns_is_replaced(tmp_path: Path) -> None:
    directory = _write_release_tree(tmp_path)
    api = _FakeApi(
        release_exists=True,
        existing_body="前言\n\n<!-- easyqc:assets:start -->旧的\n<!-- easyqc:assets:end -->\n后记",
    )

    publisher.publish(directory, TAG, _github(api))

    changes = json.loads(api.requests("PATCH", "/releases/4242")[0])
    assert changes["body"].startswith("前言\n\n" + publisher.NOTES_START)
    assert changes["body"].endswith(publisher.NOTES_END + "\n后记")
    assert "旧的" not in changes["body"]


def test_a_release_whose_block_is_already_current_is_left_alone(tmp_path: Path) -> None:
    directory = _write_release_tree(tmp_path)
    first = _FakeApi()
    publisher.publish(directory, TAG, _github(first))
    again = _FakeApi(release_exists=True, existing_body=first.release_body)

    publisher.publish(directory, TAG, _github(again))

    assert not [entry for entry in again.log if entry[0] == "PATCH"]


def test_a_release_with_one_marker_only_stops_before_anything_is_sent(tmp_path: Path) -> None:
    directory = _write_release_tree(tmp_path)
    api = _FakeApi(release_exists=True, existing_body=f"说明\n{publisher.NOTES_START}\n没有结尾")

    with pytest.raises(publisher.PublishError, match="only one of the two"):
        publisher.publish(directory, TAG, _github(api))
    assert not any(entry[0] == "POST" and "/assets?" in entry[1] for entry in api.log)


def test_an_upload_whose_reported_size_differs_stops_the_publish(tmp_path: Path) -> None:
    directory = _write_release_tree(tmp_path)

    with pytest.raises(publisher.PublishError, match="linux-x86_64.*size"):
        publisher.publish(directory, TAG, _github(_FakeApi(reported_size_delta=-1)))


def test_an_api_error_names_the_status_and_message_but_never_the_token(tmp_path: Path) -> None:
    directory = _write_release_tree(tmp_path)

    with pytest.raises(publisher.PublishError, match="creating the release.*403.*Resource not accessible") as caught:
        publisher.publish(directory, TAG, _github(_FakeApi(create_status=403)))

    assert TOKEN not in str(caught.value)


def test_an_unreachable_api_is_reported(tmp_path: Path) -> None:
    def refusing(method: str, url: str, headers: dict, body: bytes | None):
        raise OSError("connection refused")

    github = publisher.GitHub(
        REPOSITORY, TOKEN, api_url="https://api.invalid", uploads_url="https://uploads.invalid",
        transport=refusing,
    )

    with pytest.raises(publisher.PublishError, match="cannot reach the GitHub API"):
        publisher.publish(_write_release_tree(tmp_path), TAG, github)


# ---- the latest build ---------------------------------------------------------


def test_a_manual_run_publishes_to_the_latest_build_prerelease_and_points_its_tag(
    tmp_path: Path, product_version: None,
) -> None:
    directory = _write_release_tree(tmp_path)
    api = _FakeApi(release_exists=False)

    names = publisher.publish(directory, LATEST, _github(api), commit=COMMIT, built_at=BUILT_AT)

    assert names == EVERYTHING
    assert api.names() == names
    assert api.tags == {LATEST: COMMIT}
    assert [(entry[0], entry[1].rsplit("/api", 1)[1]) for entry in api.log[:5]] == [
        ("GET", f"/repos/{REPOSITORY}/git/ref/tags/{LATEST}"),
        ("POST", f"/repos/{REPOSITORY}/git/refs"),
        ("GET", f"/repos/{REPOSITORY}/releases/tags/{LATEST}"),
        ("GET", f"/repos/{REPOSITORY}/releases?per_page=100"),
        ("POST", f"/repos/{REPOSITORY}/releases"),
    ]
    assert json.loads(api.log[1][3]) == {"ref": f"refs/tags/{LATEST}", "sha": COMMIT}
    created = json.loads(api.log[4][3])
    assert created["tag_name"] == LATEST
    assert created["target_commitish"] == COMMIT
    assert created["prerelease"] is True and created["draft"] is True
    assert api.release_prerelease is True and api.draft is False
    assert created["name"] == f"EasyQC 最新构建（{VERSION}，{COMMIT[:7]}，{BUILT_AT}）"
    assert "不是正式版" in created["body"] and f"`{COMMIT[:7]}`" in created["body"]
    # The release of a version tag is not touched.
    assert not any(entry[1].endswith(f"/releases/tags/{TAG}") for entry in api.log)


def test_the_latest_build_replaces_what_the_previous_run_left(tmp_path: Path, product_version: None) -> None:
    directory = _write_release_tree(tmp_path)
    api = _FakeApi(
        release_exists=True,
        existing_body=f"{publisher.NOTES_START}\n上一版\n{publisher.NOTES_END}",
        existing_assets=(PORTABLE_NAMES["macos-arm64"], "STALE.txt"),
    )
    api.tags[LATEST] = "b" * 40

    publisher.publish(directory, LATEST, _github(api), commit=COMMIT, built_at=BUILT_AT)

    moves = api.requests("PATCH", f"/git/refs/tags/{LATEST}")
    assert moves == [json.dumps({"sha": COMMIT, "force": True}).encode()]
    assert api.tags[LATEST] == COMMIT
    changes = json.loads(api.requests("PATCH", "/releases/4242")[0])
    assert changes["name"] == f"EasyQC 最新构建（{VERSION}，{COMMIT[:7]}，{BUILT_AT}）"
    assert changes["prerelease"] is True
    assert "上一版" not in changes["body"]
    assert api.names().count(PORTABLE_NAMES["macos-arm64"]) == 1
    assert "STALE.txt" in api.names()


def test_a_tag_that_is_already_on_the_commit_is_not_moved(tmp_path: Path, product_version: None) -> None:
    directory = _write_release_tree(tmp_path)
    api = _FakeApi(release_exists=True)
    api.tags[LATEST] = COMMIT

    publisher.publish(directory, LATEST, _github(api), commit=COMMIT, built_at=BUILT_AT)

    assert not api.requests("PATCH", f"/git/refs/tags/{LATEST}")
    assert not api.requests("POST", "/git/refs")


def test_a_tag_that_is_neither_a_version_nor_the_latest_build_is_refused(tmp_path: Path) -> None:
    api = _FakeApi()

    with pytest.raises(publisher.PublishError, match="experiment"):
        publisher.publish(_write_release_tree(tmp_path), "experiment", _github(api))
    assert api.log == []


def test_the_latest_build_needs_the_commit_that_was_built(tmp_path: Path) -> None:
    directory = _write_release_tree(tmp_path)
    api = _FakeApi()

    with pytest.raises(publisher.PublishError, match="--commit"):
        publisher.publish(directory, LATEST, _github(api))
    with pytest.raises(publisher.PublishError, match="--commit"):
        publisher.publish(directory, LATEST, _github(api), commit="abc")
    assert api.log == []


# ---- the real request path ----------------------------------------------------


def test_publish_over_real_http_against_a_local_server(tmp_path: Path, product_version: None) -> None:
    """The same endpoints served over HTTP: the script's own request code sends and reads everything."""
    directory = _write_release_tree(tmp_path)
    api = _FakeApi(existing_assets=("STALE.bin",), release_exists=True)
    with api.serve() as (api_url, uploads_url):
        github = RealGitHub(REPOSITORY, TOKEN, api_url=api_url, uploads_url=uploads_url)
        names = publisher.publish(directory, LATEST, github, commit=COMMIT, built_at=BUILT_AT)

    assert names == EVERYTHING
    assert api.tags == {LATEST: COMMIT}
    assert "STALE.bin" in api.names()
    uploaded = {name: payload for name, payload in api.assets.values()}
    assert uploaded["SHA256SUMS"] == (directory / "SHA256SUMS").read_bytes()
    assert uploaded[f"EasyQC-{VERSION}-windows-x86_64.manifest.json"] == (
        directory / "windows-x86_64" / f"EasyQC-{VERSION}-windows-x86_64-1" / "artifact-manifest.json"
    ).read_text(encoding="utf-8").encode()
    assert uploaded[PORTABLE_NAMES["macos-arm64"]] == (
        directory / "macos-arm64" / f"EasyQC-{VERSION}-macos-arm64-1" / "portable" / PORTABLE_NAMES["macos-arm64"]
    ).read_bytes()
    assert uploaded[NAMES["macos-arm64"]] == (
        directory / "macos-arm64" / f"EasyQC-{VERSION}-macos-arm64-1" / NAMES["macos-arm64"]
    ).read_bytes()
    upload_paths = [entry[1] for entry in api.log if entry[0] == "POST" and "assets?name=" in entry[1]]
    assert len(upload_paths) == len(EVERYTHING)
    assert all(path.startswith(f"/uploads/repos/{REPOSITORY}/releases/4242/assets?name=") for path in upload_paths)
    # The tag did not exist and was created; the release is rewritten; then its assets are read.
    marker = f"/repos/{REPOSITORY}/"
    others = [
        (method, url.split(marker, 1)[1])
        for method, url, *_ in api.log
        if not (method == "POST" and "assets?name=" in url)
    ]
    assert others == [
        ("GET", f"git/ref/tags/{LATEST}"),
        ("POST", "git/refs"),
        ("GET", f"releases/tags/{LATEST}"),
        ("PATCH", "releases/4242"),
        ("GET", "releases/4242/assets?per_page=100"),
    ]
    # Over HTTP the server sees request paths, so that is what the log holds.
    assert all(
        url.startswith(f"/api/repos/{REPOSITORY}/")
        for method, url, *_ in api.log
        if not (method == "POST" and "assets?name=" in url)
    )


def test_main_reports_what_it_uploaded_and_what_went_wrong(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    directory = _write_release_tree(tmp_path)
    api = _FakeApi()
    monkeypatch.setenv("GITHUB_REPOSITORY", REPOSITORY)
    monkeypatch.setenv("GITHUB_TOKEN", TOKEN)
    monkeypatch.setattr(publisher, "GitHub", lambda *args, **kwargs: _github(api))

    assert publisher.main(["--tag", TAG, "--directory", str(directory)]) == 0
    printed = capsys.readouterr().out
    assert f"uploaded {NAMES['macos-arm64']}" in printed
    assert f"uploaded {PORTABLE_NAMES['windows-x86_64']}" in printed

    monkeypatch.delenv("GITHUB_TOKEN")
    monkeypatch.delenv("GH_TOKEN", raising=False)
    assert publisher.main(["--tag", TAG, "--directory", str(directory)]) == 1
    assert "GH_TOKEN or GITHUB_TOKEN is required" in capsys.readouterr().err
