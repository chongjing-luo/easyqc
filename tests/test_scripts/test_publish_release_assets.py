"""Attaching the built installers to the GitHub Release of a tag.

The manual says installers are published on the Releases page.  The publisher
runs in the installer workflow once every platform has built: it checks each
downloaded installer against the checksum and the manifest built with it, finds
or creates the release of the tag, replaces same-named assets and uploads.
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
REPOSITORY = "example/easyqc"
TOKEN = "ghs_" + "t" * 36
RealGitHub = publisher.GitHub  # taken before a test replaces publisher.GitHub
NAMES = {target: publisher.installer_name(VERSION, target) for target in publisher.TARGETS}


def _write_release_tree(
    root: Path, version: str = VERSION, *, corrupt: str | None = None, omit: str | None = None
) -> Path:
    """What the three build jobs leave behind: one directory per target."""
    for target in publisher.TARGETS:
        if target == omit:
            continue
        directory = root / "release" / target / f"EasyQC-{version}-{target}-1-1"
        directory.mkdir(parents=True)
        payload = bytes(range(256)) * (17 + len(target)) + target.encode()
        digest = hashlib.sha256(payload).hexdigest()
        (directory / NAMES[target]).write_bytes(payload)
        (directory / "SHA256SUMS").write_text(f"{digest}  {NAMES[target]}\n", encoding="utf-8")
        (directory / "artifact-manifest.json").write_text(
            json.dumps(
                {
                    "artifact": NAMES[target], "product": "EasyQC",
                    "schema": "easyqc-native-artifact-v1", "sha256": digest, "signed": False,
                    "size_bytes": len(payload), "source_revision": "a" * 40,
                    "target": target, "version": version,
                }
            ),
            encoding="utf-8",
        )
        if target == corrupt:
            (directory / NAMES[target]).write_bytes(payload + b"x")
    return root / "release"


class _FakeApi:
    """Answers the four endpoints the publisher uses the way the GitHub API does.

    Used directly as the transport of the tests, and behind a local HTTP server
    by the test that exercises the real request path.
    """

    def __init__(
        self,
        *,
        existing_assets: tuple[str, ...] = (),
        create_status: int = 201,
        upload_status: int = 201,
        reported_size_delta: int = 0,
    ) -> None:
        self.release_id = 4242
        self.release_exists = bool(existing_assets)
        self.draft = False
        self.create_status = create_status
        self.upload_status = upload_status
        self.reported_size_delta = reported_size_delta
        self.next_asset_id = 900
        self.assets: dict[int, tuple[str, bytes]] = {}
        for name in existing_assets:
            self.next_asset_id += 1
            self.assets[self.next_asset_id] = (name, b"old")
        self.log: list[tuple[str, str, dict, bytes | None]] = []

    def __call__(self, method: str, url: str, headers: dict, body: bytes | None):
        return self.answer(method, url, headers, body)

    def answer(self, method: str, url: str, headers: dict, body: bytes | None) -> tuple[int, bytes]:
        # Recorded here, so that requests arriving over the local HTTP server are kept too.
        self.log.append((method, url, dict(headers), body))
        marker = "/repos/"
        if marker not in url:
            return 404, b'{"message": "Not Found"}'
        prefix, rest = url.split(marker, 1)
        path, _, query = rest.partition("?")
        parts = [urllib.parse.unquote(part) for part in path.split("/")]
        # OWNER/NAME is two path segments: [owner, name, "releases", ...]
        if len(parts) < 3 or "/".join(parts[:2]) != REPOSITORY or parts[2] != "releases":
            return 404, b'{"message": "Not Found"}'
        tail = parts[3:]
        if method == "GET" and tail[:1] == ["tags"]:
            if self.release_exists and not self.draft:
                return 200, json.dumps({"id": self.release_id, "tag_name": tail[1]}).encode()
            return 404, b'{"message": "Not Found"}'
        if method == "GET" and tail == []:
            listed = [{"id": self.release_id, "tag_name": TAG, "draft": self.draft}]
            return 200, json.dumps(listed if self.release_exists else []).encode()
        if method == "POST" and tail == []:
            if self.release_exists:
                return 422, b'{"message": "Validation Failed"}'
            if self.create_status != 201:
                return self.create_status, b'{"message": "Resource not accessible by integration"}'
            self.release_exists = True
            self.draft = json.loads(body or b"{}")["draft"]
            return self.create_status, json.dumps({"id": self.release_id, **json.loads(body or b"{}")}).encode()
        # DELETE /repos/OWNER/NAME/releases/assets/{asset_id} names no release.
        if method == "DELETE" and len(tail) == 2 and tail[0] == "assets":
            if self.assets.pop(int(tail[1]), None) is None:
                return 404, b'{"message": "Not Found"}'
            return 204, b""
        if tail[:1] != [str(self.release_id)]:
            return 404, b'{"message": "Not Found"}'
        tail = tail[1:]
        if method == "PATCH" and tail == []:
            self.draft = json.loads(body or b"{}")["draft"]
            return 200, json.dumps({"id": self.release_id, "draft": self.draft}).encode()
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


# ---- what is published --------------------------------------------------------


def test_each_installer_is_checked_against_the_checksum_and_manifest_built_with_it(tmp_path: Path) -> None:
    directory = _write_release_tree(tmp_path)

    assets, checksums = publisher.collect_assets(directory, VERSION)

    assert [asset.name for asset in assets[:3]] == [NAMES[target] for target in publisher.TARGETS]
    combined = directory / "SHA256SUMS"
    combined.write_text(checksums, encoding="utf-8")
    for asset in assets[:3]:
        assert hashlib.sha256(asset.path.read_bytes()).hexdigest() == asset.sha256
        assert f"{asset.sha256}  {asset.name}\n" in checksums
    # The manifests of the three targets share one file name: they are published under their own.
    assert [asset.name for asset in assets[3:]] == [
        f"EasyQC-{VERSION}-{target}.manifest.json" for target in publisher.TARGETS
    ]


def test_a_platform_without_an_installer_stops_the_publish(tmp_path: Path) -> None:
    directory = _write_release_tree(tmp_path, omit="windows-x86_64")

    with pytest.raises(publisher.PublishError, match="windows-x86_64"):
        publisher.collect_assets(directory, VERSION)


def test_a_download_that_no_longer_matches_its_checksum_stops_the_publish(tmp_path: Path) -> None:
    directory = _write_release_tree(tmp_path, corrupt="macos-arm64")

    with pytest.raises(publisher.PublishError, match="macos-arm64.*SHA256SUMS"):
        publisher.collect_assets(directory, VERSION)


def test_a_tag_that_is_not_a_version_is_refused() -> None:
    assert publisher.tag_version("v1.4.1") == "1.4.1"
    for tag in ("1.4.1", "v1.x", "release-1", "v1.4.1-"):
        with pytest.raises(publisher.PublishError, match=tag):
            publisher.tag_version(tag)


# ---- the release --------------------------------------------------------------


def test_the_release_is_created_when_the_tag_has_none(tmp_path: Path) -> None:
    directory = _write_release_tree(tmp_path)
    api = _FakeApi()

    names = publisher.publish(directory, TAG, _github(api))

    assert names[:3] == [NAMES[target] for target in publisher.TARGETS]
    assert names[3] == "SHA256SUMS"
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
    assert f"EasyQC-{VERSION}-macos-arm64.dmg" in created["body"]
    uploads = [entry for entry in api.log if entry[0] == "POST" and "/assets?" in entry[1]]
    assert all(entry[1].startswith(f"https://uploads.github.invalid/uploads/repos/{REPOSITORY}/releases/4242/assets?name=") for entry in uploads)
    assert all(entry[2]["Content-Type"] == "application/octet-stream" for entry in uploads)
    assert api.assets[901][1] == (directory / "linux-x86_64" / f"EasyQC-{VERSION}-linux-x86_64-1-1" / NAMES["linux-x86_64"]).read_bytes()
    assert api.assets[904][0] == "SHA256SUMS"


def test_an_existing_release_is_reused_and_same_named_assets_are_replaced(tmp_path: Path) -> None:
    directory = _write_release_tree(tmp_path)
    api = _FakeApi(existing_assets=(NAMES["linux-x86_64"], "NOTES.txt"))

    publisher.publish(directory, TAG, _github(api))

    assert not any(entry[0] == "POST" and entry[1].endswith("/releases") for entry in api.log)
    deletes = [entry for entry in api.log if entry[0] == "DELETE"]
    assert [entry[1].rsplit("/", 1)[1] for entry in deletes] == ["901"]
    assert "NOTES.txt" in api.names()
    assert api.names().count(NAMES["linux-x86_64"]) == 1


def test_an_interrupted_publish_loses_one_file_at_most_and_can_be_repeated(tmp_path: Path) -> None:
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

    api = _FakeApi()
    api.upload_status = 500
    with pytest.raises(publisher.PublishError):
        publisher.publish(directory, TAG, _github(api))
    assert api.draft is True
    api.upload_status = 201
    api.assets.clear()
    assert publisher.publish(directory, TAG, _github(api)) == api.names()
    assert api.draft is False
    assert sum(entry[0] == "POST" and entry[1].endswith("/releases") for entry in api.log) == 1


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


# ---- the real request path ----------------------------------------------------


def test_publish_over_real_http_against_a_local_server(tmp_path: Path) -> None:
    """The same endpoints served over HTTP: the script's own request code sends and reads everything."""
    directory = _write_release_tree(tmp_path)
    api = _FakeApi(existing_assets=("STALE.bin",))
    with api.serve() as (api_url, uploads_url):
        github = RealGitHub(REPOSITORY, TOKEN, api_url=api_url, uploads_url=uploads_url)
        names = publisher.publish(directory, TAG, github)

    assert names[:4] == [NAMES[target] for target in publisher.TARGETS] + ["SHA256SUMS"]
    assert "STALE.bin" in api.names()
    uploaded = {name: payload for name, payload in api.assets.values()}
    assert uploaded["SHA256SUMS"] == (directory / "SHA256SUMS").read_bytes()
    assert uploaded[f"EasyQC-{VERSION}-windows-x86_64.manifest.json"] == (
        directory / "windows-x86_64" / f"EasyQC-{VERSION}-windows-x86_64-1-1" / "artifact-manifest.json"
    ).read_bytes()
    assert uploaded[NAMES["macos-arm64"]] == (
        directory / "macos-arm64" / f"EasyQC-{VERSION}-macos-arm64-1-1" / NAMES["macos-arm64"]
    ).read_bytes()
    upload_paths = [entry[1] for entry in api.log if entry[0] == "POST" and "assets?name=" in entry[1]]
    assert len(upload_paths) == 7
    assert all(path.startswith(f"/uploads/repos/{REPOSITORY}/releases/4242/assets?name=") for path in upload_paths)
    # The release exists and nothing in it has the name of a new asset: no create, no delete.
    others = [(method, path) for method, path, *_ in api.log if not (method == "POST" and "assets?name=" in path)]
    assert [method for method, _ in others] == ["GET", "GET", "PATCH"]
    assert all(path.startswith(f"/api/repos/{REPOSITORY}/") for _, path in others)


def test_main_reports_what_it_uploaded_and_what_went_wrong(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture) -> None:
    directory = _write_release_tree(tmp_path)
    api = _FakeApi()
    monkeypatch.setenv("GITHUB_REPOSITORY", REPOSITORY)
    monkeypatch.setenv("GITHUB_TOKEN", TOKEN)
    monkeypatch.setattr(publisher, "GitHub", lambda *args, **kwargs: _github(api))

    assert publisher.main(["--tag", TAG, "--directory", str(directory)]) == 0
    assert f"uploaded {NAMES['macos-arm64']}" in capsys.readouterr().out

    monkeypatch.delenv("GITHUB_TOKEN")
    monkeypatch.delenv("GH_TOKEN", raising=False)
    assert publisher.main(["--tag", TAG, "--directory", str(directory)]) == 1
    assert "GH_TOKEN or GITHUB_TOKEN is required" in capsys.readouterr().err
