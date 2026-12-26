from __future__ import annotations

import sys
from pathlib import Path

import pytest

from core.application_paths import (
    CHECKOUT_DATA_FOLDER,
    ApplicationPathError,
    bring_state_from_source_folder,
    resolve_application_state_root,
)


def test_source_checkout_keeps_its_state_in_one_folder_of_its_own(
    tmp_path: Path,
) -> None:
    source = tmp_path / "source checkout"

    result = resolve_application_state_root(
        version="1.0.0",
        frozen=False,
        source_root=source,
        environment={},
        user_data_root=tmp_path / "ignored",
    )

    assert result == source.resolve() / "userdata"
    assert not result.exists()


def test_git_ignores_the_data_folder_of_a_checkout() -> None:
    rules = (Path(__file__).parents[2] / ".gitignore").read_text(encoding="utf-8")

    assert f"/{CHECKOUT_DATA_FOLDER}/" in rules.splitlines()


def _old_checkout(root: Path) -> Path:
    root.mkdir()
    (root / "projects.json").write_text('{"projects": {}}', encoding="utf-8")
    (root / "list_generators.json").write_text("[]", encoding="utf-8")
    (root / "modules").mkdir()
    (root / "modules" / "a.json").write_text("{}", encoding="utf-8")
    (root / "easyqc.py").write_text("", encoding="utf-8")
    return root


def test_state_beside_an_old_checkout_is_copied_once(tmp_path: Path) -> None:
    source = _old_checkout(tmp_path / "easyqc")
    target = source / "userdata"

    brought = bring_state_from_source_folder(source, target)

    assert brought == ("list_generators.json", "modules", "projects.json")
    assert (target / "projects.json").read_bytes() == (source / "projects.json").read_bytes()
    assert (target / "modules" / "a.json").read_text(encoding="utf-8") == "{}"
    assert sorted(path.name for path in target.iterdir()) == sorted(brought)

    # Later changes stay: the old files no longer count.
    (target / "projects.json").write_text('{"projects": {"new": "/x"}}', encoding="utf-8")
    (target / "list_generators.json").unlink()
    assert bring_state_from_source_folder(source, target) == ()
    assert "new" in (target / "projects.json").read_text(encoding="utf-8")


def test_an_interrupted_copy_is_continued_and_keeps_what_is_there(tmp_path: Path) -> None:
    # Not "EasyQC": on a case-insensitive filesystem (macOS, Windows) that is the source itself.
    source, target = _old_checkout(tmp_path / "easyqc"), tmp_path / "state"
    target.mkdir()
    (target / "list_generators.json").write_text('["mine"]', encoding="utf-8")

    assert bring_state_from_source_folder(source, target) == ("modules", "projects.json")
    assert (target / "list_generators.json").read_text(encoding="utf-8") == '["mine"]'


def test_nothing_is_created_without_old_state(tmp_path: Path) -> None:
    assert bring_state_from_source_folder(tmp_path / "none", tmp_path / "EasyQC") == ()
    assert not (tmp_path / "EasyQC").exists()


def test_a_copy_that_fails_is_reported(tmp_path: Path) -> None:
    source = _old_checkout(tmp_path / "easyqc")
    blocked = tmp_path / "file"
    blocked.write_text("", encoding="utf-8")

    with pytest.raises(ApplicationPathError, match="list_generators.json"):
        bring_state_from_source_folder(source, blocked / "EasyQC")


def test_frozen_application_uses_external_per_user_versioned_state(
    tmp_path: Path,
) -> None:
    user_data = tmp_path / "user data" / "EasyQC"

    result = resolve_application_state_root(
        version="1.2.3",
        frozen=True,
        source_root=tmp_path / "source checkout",
        environment={},
        user_data_root=user_data,
    )

    assert result == user_data.resolve() / "native-1.2.3"
    assert not result.exists()


def test_explicit_absolute_data_root_is_available_for_managed_deployments(
    tmp_path: Path,
) -> None:
    override = tmp_path / "controlled state"

    result = resolve_application_state_root(
        version="1.0.0",
        frozen=True,
        source_root=tmp_path / "source checkout",
        environment={"EASYQC_DATA_ROOT": str(override)},
        user_data_root=tmp_path / "ignored",
    )

    assert result == override.resolve()
    assert not result.exists()


@pytest.mark.parametrize(
    ("version", "environment", "message"),
    [
        ("v1.0.0", {}, "version"),
        ("1.0.0", {"EASYQC_DATA_ROOT": "relative/path"}, "absolute"),
        ("1.0.0", {"EASYQC_DATA_ROOT": "/tmp/../tmp/easyqc"}, "canonical"),
    ],
)
def test_application_state_root_rejects_ambiguous_identity_or_override(
    tmp_path: Path,
    version: str,
    environment: dict[str, str],
    message: str,
) -> None:
    if message == "canonical" and sys.platform == "win32":
        # The POSIX spelling is not an absolute Windows path, so the
        # absolute-path guard fires before canonicalization can reject it.
        message = "absolute"

    with pytest.raises(ApplicationPathError, match=message):
        resolve_application_state_root(
            version=version,
            frozen=True,
            source_root=tmp_path / "source checkout",
            environment=environment,
            user_data_root=tmp_path / "user data",
        )
