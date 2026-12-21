"""Strict schema-v3 rating safety tests."""

from __future__ import annotations

from contextlib import contextmanager
import errno
import json
import os
from pathlib import Path

import pytest

from core.rating_identity import RatingIdentity, canonical_rating_path
from core.rating_service import (
    RatingIdentityConflictError,
    RatingScanError,
    RatingService,
    RatingServiceError,
)
from models.project import Project
from models.rating import Rating


def _rating(
    module_name: str = "AnatQC",
    rater: str = "rater_1",
    easyqcid: str = "SUB001-session-1",
) -> Rating:
    return Rating.from_legacy_dict(
        {
            "name": module_name,
            "label": "Anatomical QC",
            "rater": rater,
            "easyqcid": easyqcid,
            "scores": {
                "1": {
                    "label": "Overall", "num": "Poor,Good",
                    "num_": "Poor,Good", "value": "Good",
                }
            },
            "tags": {"1": {"label": "Review", "value": False}},
            "notes": None,
            "time": "2026-07-28 10:00:00",
            "code": "viewer {image}",
            "code_exe": {"0": "viewer image.nii.gz"},
            "interper": "shell",
            "control": True,
            "select_filter": None,
            "showing": True,
        }
    )


def _project(tmp_path: Path) -> Project:
    return Project("SYNTHETIC", tmp_path / "easyqc_SYNTHETIC")


def _current_payload(rating: Rating) -> dict:
    payload = rating.to_legacy_dict()
    payload["schema_version"] = 3
    return payload


def test_save_holds_writer_lock_across_collision_guard_and_publish(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    project = _project(tmp_path)
    service = RatingService(project)
    rating = _rating()
    target = canonical_rating_path(
        project.rating_dir,
        RatingIdentity("AnatQC", "rater_1", "SUB001-session-1"),
    )
    target.parent.mkdir(parents=True)
    target.write_text(
        json.dumps(_current_payload(rating), ensure_ascii=False),
        encoding="utf-8",
    )
    events: list[str] = []

    @contextmanager
    def fake_writer_lock(path: Path):
        assert path == target
        events.append("lock_enter")
        try:
            yield path
        finally:
            events.append("lock_exit")

    def guarded_load(path: Path) -> Rating:
        assert path == target
        assert events == ["lock_enter"]
        events.append("body_guard")
        return rating

    def guarded_publish(path: Path, payload: dict) -> None:
        assert path == target
        assert payload["schema_version"] == 3
        assert events == ["lock_enter", "body_guard"]
        events.append("publish")

    monkeypatch.setattr("core.rating_service.rating_write_lock", fake_writer_lock)
    monkeypatch.setattr("core.rating_service._load_rating_file", guarded_load)
    monkeypatch.setattr(
        "core.rating_service.FileUtils.safe_json_save",
        guarded_publish,
    )

    assert service.save_rating(rating) == target
    assert events == [
        "lock_enter",
        "body_guard",
        "publish",
        "lock_exit",
    ]


def test_find_rating_files_rejects_corrupt_candidate_instead_of_returning_it(
    tmp_path: Path,
) -> None:
    project = _project(tmp_path)
    identity = RatingIdentity("AnatQC", "rater_1", "SUB001")
    target = canonical_rating_path(project.rating_dir, identity)
    target.parent.mkdir(parents=True)
    target.write_text("{not json", encoding="utf-8")

    with pytest.raises(RatingScanError) as exc_info:
        RatingService.find_rating_files_in_rater_dir(
            target.parent,
            identity.module_name,
            identity.easyqcid,
            identity.rater,
        )

    assert exc_info.value.result.errors[0].path == target
    assert str(target) in str(exc_info.value)
    assert "json_load" in str(exc_info.value)
    assert "Expecting property name" in str(exc_info.value)


def test_project_scan_rejects_rating_below_an_extra_directory_level(
    tmp_path: Path,
) -> None:
    project = _project(tmp_path)
    declared = _rating(easyqcid="SUB001")
    nested_path = (
        project.rating_dir
        / "unexpected"
        / "AnatQC"
        / "rater_1"
        / "AnatQC-rater_1-SUB001.json"
    )
    nested_path.parent.mkdir(parents=True)
    nested_path.write_text(
        json.dumps(_current_payload(declared), ensure_ascii=False),
        encoding="utf-8",
    )

    scan = RatingService(project).scan_rating_records()

    assert not scan.records
    assert len(scan.errors) == 1
    assert scan.errors[0].path == nested_path
    assert scan.errors[0].code == "path_depth"


@pytest.mark.parametrize(
    ("existing_identity", "requested_identity"),
    [
        (
            ("anatqc", "rater_1", "SUB001"),
            ("AnatQC", "rater_1", "SUB001"),
        ),
        (
            ("AnatQC", "RATER_1", "SUB001"),
            ("AnatQC", "rater_1", "SUB001"),
        ),
        (
            ("AnatQC", "rater_1", "sub001"),
            ("AnatQC", "rater_1", "SUB001"),
        ),
    ],
)
def test_save_rejects_casefold_equivalent_identity_before_writing(
    existing_identity: tuple[str, str, str],
    requested_identity: tuple[str, str, str],
    tmp_path: Path,
) -> None:
    project = _project(tmp_path)
    service = RatingService(project)
    existing = service.save_rating(_rating(*existing_identity))
    requested = _rating(*requested_identity)
    requested_path = canonical_rating_path(
        project.rating_dir,
        RatingIdentity(*requested_identity),
    )
    original = existing.read_text(encoding="utf-8")

    with pytest.raises(RatingIdentityConflictError):
        service.save_rating(requested)

    assert existing.exists()
    assert existing.read_text(encoding="utf-8") == original
    # Case-insensitive filesystems (macOS APFS default) resolve the requested
    # spelling to the same file; the invariant is that no second payload was
    # written and the stored one is untouched, not that the spelling is absent.
    if requested_path.exists():
        assert requested_path.samefile(existing)


def test_save_rejects_case_variant_json_suffix_before_writing(
    tmp_path: Path,
) -> None:
    project = _project(tmp_path)
    service = RatingService(project)
    rating = _rating(easyqcid="SUB001")
    canonical = canonical_rating_path(
        project.rating_dir,
        RatingIdentity("AnatQC", "rater_1", "SUB001"),
    )
    case_variant = canonical.with_suffix(".JSON")
    case_variant.parent.mkdir(parents=True)
    original = json.dumps(_current_payload(rating), ensure_ascii=False)
    case_variant.write_text(original, encoding="utf-8")

    with pytest.raises(RatingIdentityConflictError):
        service.save_rating(rating)

    assert case_variant.read_text(encoding="utf-8") == original
    if canonical.exists():
        assert canonical.samefile(case_variant)


def _filesystem_is_case_sensitive(root: Path) -> bool:
    upper = root / "EasyQC_case_probe"
    lower = root / "easyqc_case_probe"
    upper.write_text("u", encoding="utf-8")
    try:
        if lower.exists():
            return False
        lower.write_text("l", encoding="utf-8")
        return upper.read_text(encoding="utf-8") == "u"
    finally:
        upper.unlink(missing_ok=True)
        lower.unlink(missing_ok=True)


def test_scan_reports_casefold_identity_collision(tmp_path: Path) -> None:
    if not _filesystem_is_case_sensitive(tmp_path):
        pytest.skip(
            "casefold-distinct rating files require a case-sensitive filesystem"
        )
    project = _project(tmp_path)
    service = RatingService(project)
    upper_rating = _rating(
        module_name="AnatQC",
        rater="Rater_1",
        easyqcid="SUB001",
    )
    lower_rating = _rating(
        module_name="anatqc",
        rater="rater_1",
        easyqcid="sub001",
    )
    upper = canonical_rating_path(
        project.rating_dir,
        RatingIdentity("AnatQC", "Rater_1", "SUB001"),
    )
    lower = canonical_rating_path(
        project.rating_dir,
        RatingIdentity("anatqc", "rater_1", "sub001"),
    )
    for path, rating in ((upper, upper_rating), (lower, lower_rating)):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps(_current_payload(rating), ensure_ascii=False),
            encoding="utf-8",
        )

    scan = service.scan_rating_records()

    assert {record.path for record in scan.records} == {upper, lower}
    collisions = [
        issue
        for issue in scan.errors
        if issue.code == "casefold_identity_collision"
    ]
    assert len(collisions) == 1
    assert collisions[0].path == lower
    assert str(upper) in collisions[0].message
    assert str(lower) in collisions[0].message


def _requested_target(project: Project, rating: Rating) -> Path:
    return canonical_rating_path(
        project.rating_dir,
        RatingIdentity(rating.module_name, rating.rater, rating.easyqcid),
    )


@pytest.mark.parametrize(
    "colliding_name",
    [
        "ANATQC-RATER_1-SUB001-SESSION-1.json",
        "anatqc-rater_1-SUB001-session-1.json",
        "AnatQC-RATER_1-SUB001-session-1.json",
        "AnatQC-rater_1-SUB001-SESSION-1.json",
        "AnatQC-rater_1-SUB001-session-1.JSON",
    ],
)
def test_save_names_the_casefold_colliding_json_file_it_refuses(
    colliding_name: str,
    tmp_path: Path,
) -> None:
    project = _project(tmp_path)
    rating = _rating()
    identity = RatingIdentity(rating.module_name, rating.rater, rating.easyqcid)
    target = _requested_target(project, rating)
    colliding = target.with_name(colliding_name)
    colliding.parent.mkdir(parents=True)
    original = json.dumps(_current_payload(rating), ensure_ascii=False)
    colliding.write_text(original, encoding="utf-8")

    with pytest.raises(RatingIdentityConflictError) as exc_info:
        RatingService(project).save_rating(rating)

    assert exc_info.value.path == target
    assert exc_info.value.requested == identity
    assert exc_info.value.actual is None
    assert str(exc_info.value) == (
        f"没有覆盖评分文件 {target}："
        f"评分身份与已有文件 {colliding} 只差大小写"
    )
    assert colliding.read_text(encoding="utf-8") == original
    # Case-insensitive filesystems resolve the requested spelling to the
    # colliding file; what matters is that no second payload was written.
    if target.exists():
        assert target.samefile(colliding)


@pytest.mark.parametrize(
    ("lookalike_name", "is_directory"),
    [
        ("ANATQC-RATER_1-SUB001-SESSION-1.JSON.BAK", False),
        ("ANATQC-RATER_1-SUB001-SESSION-1.JSON", True),
    ],
)
def test_save_ignores_lookalike_names_that_are_not_json_files(
    lookalike_name: str,
    is_directory: bool,
    tmp_path: Path,
) -> None:
    if is_directory and not _filesystem_is_case_sensitive(tmp_path):
        pytest.skip(
            "a directory named like the target except for case requires "
            "a case-sensitive filesystem"
        )
    project = _project(tmp_path)
    rating = _rating()
    target = _requested_target(project, rating)
    lookalike = target.with_name(lookalike_name)
    lookalike.parent.mkdir(parents=True)
    if is_directory:
        lookalike.mkdir()
    else:
        lookalike.write_text("{}", encoding="utf-8")

    assert RatingService(project).save_rating(rating) == target

    assert json.loads(target.read_text(encoding="utf-8"))["easyqcid"] == rating.easyqcid
    assert lookalike.is_dir() == is_directory
    if not is_directory:
        assert lookalike.read_text(encoding="utf-8") == "{}"


@pytest.mark.parametrize(
    ("existing_identity", "requested_identity", "level"),
    [
        (("anatqc", "rater_1", "SUB001"), ("AnatQC", "rater_1", "SUB001"), "module"),
        (("AnatQC", "RATER_1", "SUB001"), ("AnatQC", "rater_1", "SUB001"), "rater"),
    ],
)
def test_save_names_the_casefold_colliding_directory_it_refuses(
    existing_identity: tuple[str, str, str],
    requested_identity: tuple[str, str, str],
    level: str,
    tmp_path: Path,
) -> None:
    project = _project(tmp_path)
    service = RatingService(project)
    existing = service.save_rating(_rating(*existing_identity))
    requested = RatingIdentity(*requested_identity)
    requested_path = canonical_rating_path(project.rating_dir, requested)
    if level == "module":
        conflict = project.rating_dir / existing_identity[0]
        reason = f"模块名与已有的 {conflict} 只差大小写"
    else:
        conflict = project.rating_dir / existing_identity[0] / existing_identity[1]
        reason = f"评分者与已有的 {conflict} 只差大小写"

    with pytest.raises(RatingIdentityConflictError) as exc_info:
        service.save_rating(_rating(*requested_identity))

    assert exc_info.value.path == requested_path
    assert exc_info.value.requested == requested
    assert exc_info.value.actual is None
    assert str(exc_info.value) == (
        f"没有覆盖评分文件 {requested_path}：{reason}"
    )
    assert existing.exists()


def _record_stat_calls(monkeypatch: pytest.MonkeyPatch) -> list[Path]:
    """Return the list every stat-family call is appended to while patched.

    This interpreter's pathlib talks to the kernel through ``Path._accessor``
    (bound at import), so ``Path.exists()`` / ``Path.is_file()`` never look up
    ``os.stat``; hooking both layers records each call exactly once.
    """
    calls: list[Path] = []

    def spying(original):
        def wrapper(path, *args, **kwargs):
            if isinstance(path, (str, bytes, os.PathLike)):
                calls.append(Path(os.fsdecode(path)))
            return original(path, *args, **kwargs)

        return wrapper

    accessor = getattr(Path, "_accessor", None)
    if accessor is not None:
        monkeypatch.setattr(
            type(accessor),
            "stat",
            staticmethod(spying(type(accessor).stat)),
        )
    monkeypatch.setattr(os, "stat", spying(os.stat))
    monkeypatch.setattr(os, "lstat", spying(os.lstat))
    return calls


def _large_rater_directory(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """A rater directory holding 2,000 unrelated ratings, with a recorder on
    every stat-family call: service, rating, its target, the others, calls."""

    project = _project(tmp_path)
    service = RatingService(project)
    rating = _rating()
    target = _requested_target(project, rating)
    target.parent.mkdir(parents=True)
    unrelated = {
        target.with_name(f"AnatQC-rater_1-OTHER{index:05d}.json")
        for index in range(2_000)
    }
    for path in unrelated:
        path.touch()
    return service, rating, target, unrelated, _record_stat_calls(monkeypatch)


def test_save_does_not_stat_unrelated_files_in_a_large_rater_directory(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    service, rating, target, unrelated, stat_calls = _large_rater_directory(
        tmp_path, monkeypatch
    )

    assert service.save_rating(rating) == target

    # The old check paid one stat per directory entry: 2,000 here.
    assert len([path for path in stat_calls if path in unrelated]) < 10


def test_casefold_collision_is_the_only_sibling_the_save_check_stats(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """Control for the recorder: a real casefold collision among the siblings
    is still found, and it is the only sibling entry the check looks at."""

    service, rating, target, unrelated, stat_calls = _large_rater_directory(
        tmp_path, monkeypatch
    )
    assert service.save_rating(rating) == target

    colliding = target.with_name("AnatQC-rater_1-SUB001-SESSION-1.json")
    colliding.write_text("{}", encoding="utf-8")
    if target.read_text(encoding="utf-8") == "{}":
        # One file on a case-insensitive filesystem (macOS, Windows): a name
        # that differs from the target's by case alone cannot exist beside it.
        pytest.skip("filesystem is case-insensitive")
    stat_calls.clear()
    with pytest.raises(RatingIdentityConflictError):
        service.save_rating(rating)
    assert [
        path for path in stat_calls if path in unrelated | {colliding}
    ] == [colliding]


def _can_list(directory: Path) -> bool:
    try:
        os.listdir(directory)
    except OSError:
        return False
    return True


@pytest.mark.parametrize("obstacle", ["regular_file", "mode_0o300"])
def test_save_reports_a_rater_directory_it_cannot_list(
    obstacle: str,
    tmp_path: Path,
) -> None:
    project = _project(tmp_path)
    rating = _rating()
    target = _requested_target(project, rating)
    target.parent.mkdir(parents=True)
    if obstacle == "regular_file":
        target.parent.rmdir()
        target.parent.write_text("not a directory", encoding="utf-8")
        expected_errno = errno.ENOTDIR
    else:
        # Searchable and writable but not listable: the save gets as far as
        # the conflict check, and listing the directory is the call that fails.
        target.parent.chmod(0o300)
        if _can_list(target.parent):
            target.parent.chmod(0o700)
            pytest.skip("this account or filesystem ignores directory permission bits")
        expected_errno = errno.EACCES
    try:
        with pytest.raises(RatingServiceError) as exc_info:
            RatingService(project).save_rating(rating)
    finally:
        if obstacle == "mode_0o300":
            target.parent.chmod(0o700)

    assert type(exc_info.value) is RatingServiceError
    assert isinstance(exc_info.value.__cause__, OSError)
    assert exc_info.value.__cause__.errno == expected_errno
    assert str(exc_info.value) == (
        f"cannot inspect rating files in {target.parent}: {exc_info.value.__cause__}"
    )
    assert not target.exists()


def test_scan_names_a_broken_rating_file_once(tmp_path: Path) -> None:
    """T75：解析失败的消息自己带着路径，扫描拼出的那一行不再重复一遍路径。"""
    project = _project(tmp_path)
    identity = RatingIdentity("AnatQC", "rater_1", "SUB001")
    target = canonical_rating_path(project.rating_dir, identity)
    target.parent.mkdir(parents=True)
    target.write_text("{not json", encoding="utf-8")

    with pytest.raises(RatingScanError) as exc_info:
        RatingService.find_rating_files_in_rater_dir(
            target.parent,
            identity.module_name,
            identity.easyqcid,
            identity.rater,
        )

    message = str(exc_info.value)
    assert message.count(str(target)) == 1
    assert f"文件 {target}（json_load）：Expecting property name" in message
