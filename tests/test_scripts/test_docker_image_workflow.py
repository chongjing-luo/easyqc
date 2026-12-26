"""The Docker image workflow, read as text: what it must always do and never do.

It is the only way the image reaches people, and its one job holds the only
token that can write to the registry.  These tests are the contract between
the workflow and what it runs — packaging/build_docker_image.py and
scripts/ci_annotations.py — and what it is allowed to do with the token.
"""

from __future__ import annotations

from pathlib import Path
import re


def _workflow_text() -> str:
    root = Path(__file__).resolve().parents[2]
    return (root / ".github" / "workflows" / "docker-image.yml").read_text(encoding="utf-8")


def _step(text: str, name: str) -> str:
    """The body of one step, from its name up to the next step."""

    return text.split(f"name: {name}", 1)[1].split("\n      - name:", 1)[0]


def _run_block(text: str, name: str) -> str:
    """The commands of one step: what follows its ``run:``, a block or a single line."""

    return _step(text, name).split("\n        run:", 1)[1].lstrip("|")


_STEP_NAMES = (
    "Resolve the version and the tags to publish",
    "Build and verify the image",
    "Log in to the registry",
    "Publish",
    "Forget the local copy, pull back what was published and verify it",
    "Log out of the registry",
)


def test_the_workflow_runs_for_a_release_tag_and_by_hand_only() -> None:
    text = _workflow_text()

    assert "workflow_dispatch:" in text
    assert "tags:" in text and "- 'v*'" in text
    assert "pull_request" not in text
    assert "cancel-in-progress: false" in text
    assert "timeout-minutes: 45" in text
    assert "continue-on-error" not in text
    for name in _STEP_NAMES:
        assert text.count(f"name: {name}") == 1, name


def test_every_action_is_pinned_to_a_commit() -> None:
    uses = re.findall(r"^\s*-?\s*uses:\s*([^\s]+)\s*$", _workflow_text(), flags=re.MULTILINE)

    assert uses
    for action in uses:
        assert re.search(r"@[0-9a-f]{40}$", action), action


def test_only_this_job_may_write_to_the_registry_and_nothing_to_the_repository() -> None:
    text = _workflow_text()
    before_job, job = text.split("  image:", 1)

    assert "permissions:\n  contents: read\n" in before_job
    assert "    permissions:\n      contents: read\n      packages: write\n" in job
    assert "contents: write" not in text
    assert "id-token" not in text
    assert "secrets." not in text, "no personal token: the workflow's own is enough"


def test_the_registry_login_uses_the_workflow_token_through_standard_input_only() -> None:
    text = _workflow_text()
    login = _step(text, "Log in to the registry")

    assert "GH_TOKEN: ${{ github.token }}" in login
    assert 'docker login ghcr.io --username "$GITHUB_ACTOR" --password-stdin' in login
    assert "--password " not in login
    for name in _STEP_NAMES:
        assert "${{ github.token }}" not in _run_block(text, name), f"{name}: the token is not written into a command"


def test_a_release_tag_publishes_the_version_and_latest_and_a_manual_run_neither() -> None:
    """A release tag names what the source carries and owns ``<version>`` and
    ``latest``.  A manual run may be of a branch: it publishes ``<version>-<commit>``
    and ``edge``, so that code not released never takes the place of a release."""

    resolve = _run_block(_workflow_text(), "Resolve the version and the tags to publish")
    from_tag, by_hand = resolve.split("else", 1)

    assert 'if [ "${{ github.ref_name }}" != "v$version" ]; then' in from_tag
    assert "does not name the version the source carries" in from_tag
    assert "exit 1" in from_tag
    assert 'primary="$version"' in from_tag and 'moving="latest"' in from_tag
    assert 'primary="$version-${GITHUB_SHA::7}"' in by_hand and 'moving="edge"' in by_hand
    assert "latest" not in by_hand


def test_the_image_is_named_from_the_repository_in_lower_case() -> None:
    """Docker refuses an upper-case repository name; the repository is ``OWNER/NAME``."""

    resolve = _run_block(_workflow_text(), "Resolve the version and the tags to publish")

    assert 'echo "image=ghcr.io/${GITHUB_REPOSITORY,,}"' in resolve


def test_what_is_verified_is_what_was_pulled_back() -> None:
    """The local copy is thrown away before the pull, so the image that is checked
    was downloaded from the registry; and nothing is pushed after that check."""

    text = _workflow_text()
    publish = _run_block(text, "Publish")
    pull_back = _run_block(text, "Forget the local copy, pull back what was published and verify it")
    order = [
        text.index('docker push "$IMAGE:$published"'),
        text.index('docker image rm --force "easyqc:$VERSION" "$IMAGE:$PRIMARY" "$IMAGE:$MOVING"'),
        text.index('docker pull "$IMAGE:$PRIMARY"'),
        text.index('packaging/build_docker_image.py --verify "$IMAGE:$PRIMARY" --version "$VERSION"'),
    ]

    assert order == sorted(order)
    assert "$MOVING" in pull_back and "moving_id" in pull_back  # latest/edge must be the same image
    assert "docker push" not in pull_back
    assert "docker build" not in pull_back


def test_failures_are_reported_in_annotations() -> None:
    """Job logs can only be read by a signed-in reader; annotations are public.
    Each step that fails for a reason worth knowing keeps its output and hands
    the lines that say why to scripts/ci_annotations.py, still failing with the
    command's own exit code."""

    text = _workflow_text()

    for name, title, log in (
        ("Build and verify the image", "Docker image build failed", "docker-build.log"),
        (
            "Forget the local copy, pull back what was published and verify it",
            "The pulled-back image failed its check",
            "docker-pulled.log",
        ),
    ):
        step = _step(text, name)
        assert f'tee "$RUNNER_TEMP/{log}"' in step, name
        assert 'status="${PIPESTATUS[0]}"' in step, name
        assert "scripts/ci_annotations.py" in step and title in step, name
        assert 'exit "$status"' in step, name
    assert "::error" not in text


def test_the_registry_is_forgotten_even_when_a_step_fails() -> None:
    logout = _step(_workflow_text(), "Log out of the registry")

    assert "if: always()" in logout
    assert "docker logout ghcr.io" in logout
