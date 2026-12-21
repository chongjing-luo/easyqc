"""Strict schema-v3 rating persistence tests."""

from __future__ import annotations

from copy import deepcopy
import json
from pathlib import Path

import pandas as pd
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
    *,
    score: str = "Good",
) -> Rating:
    return Rating.from_legacy_dict(
        {
            "name": module_name,
            "label": "Anatomical QC",
            "rater": rater,
            "easyqcid": easyqcid,
            "scores": {
                "1": {
                    "label": "Overall",
                    "num": "Poor,Good",
                    "num_": "Poor,Good",
                    "value": score,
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


def test_save_uses_stable_exact_path_and_overwrites_latest_snapshot(
    tmp_path: Path,
) -> None:
    project = _project(tmp_path)
    service = RatingService(project)
    first = _rating(score="Poor")
    second = _rating(score="Good")

    first_path = service.save_rating(first)
    second_path = service.save_rating(second)

    expected = canonical_rating_path(
        project.rating_dir,
        RatingIdentity("AnatQC", "rater_1", "SUB001-session-1"),
    )
    assert first_path == second_path == expected
    assert first_path.name == "AnatQC-rater_1-SUB001-session-1.json"
    assert list(first_path.parent.glob("*.json")) == [first_path]
    payload = json.loads(first_path.read_text(encoding="utf-8"))
    assert payload["schema_version"] == 3
    assert payload["scores"]["1"]["value"] == "Good"


def test_score_and_tag_values_never_change_the_filename(tmp_path: Path) -> None:
    project = _project(tmp_path)
    service = RatingService(project)
    first = _rating(score="Poor")
    second = _rating(score="Good")
    second.tags["1"] = True

    assert service.save_rating(first) == service.save_rating(second)


def test_existing_canonical_body_with_another_identity_is_not_overwritten(
    tmp_path: Path,
) -> None:
    project = _project(tmp_path)
    requested = _rating()
    target = canonical_rating_path(
        project.rating_dir,
        RatingIdentity(
            requested.module_name,
            requested.rater,
            requested.easyqcid,
        ),
    )
    target.parent.mkdir(parents=True)
    foreign = _rating(easyqcid="OTHER")
    original = json.dumps(_current_payload(foreign), sort_keys=True)
    target.write_text(original, encoding="utf-8")

    with pytest.raises(RatingIdentityConflictError):
        RatingService(project).save_rating(requested)

    assert target.read_text(encoding="utf-8") == original


def test_structured_scan_keeps_valid_sibling_and_reports_bad_file(
    tmp_path: Path,
) -> None:
    project = _project(tmp_path)
    service = RatingService(project)
    valid = service.save_rating(_rating())
    bad = (
        project.rating_dir
        / "RestQC"
        / "rater_2"
        / "RestQC-rater_2-SUB002.json"
    )
    bad.parent.mkdir(parents=True)
    bad.write_text("{not json", encoding="utf-8")

    scan = service.scan_rating_records()

    assert [record.path for record in scan.records] == [valid]
    assert [issue.path for issue in scan.errors] == [bad]
    assert scan.errors[0].code == "json_load"
    with pytest.raises(RatingScanError) as exc_info:
        service.load_all_rating_records()
    assert exc_info.value.result == scan


def test_scan_rejects_file_symlink_before_loading_outside_target(
    tmp_path: Path,
) -> None:
    project = _project(tmp_path)
    outside = tmp_path / "outside.json"
    outside.write_text("{not json", encoding="utf-8")
    link = (
        project.rating_dir
        / "AnatQC"
        / "rater_1"
        / "AnatQC-rater_1-SUB001-session-1.json"
    )
    link.parent.mkdir(parents=True)
    try:
        link.symlink_to(outside)
    except OSError:
        pytest.skip("symlink creation is unavailable")

    scan = RatingService(project).scan_rating_records()

    assert not scan.records
    assert [(issue.path, issue.code) for issue in scan.errors] == [
        (link, "symlink")
    ]


def test_scan_reports_linked_directory_without_traversing_it(
    tmp_path: Path,
) -> None:
    project = _project(tmp_path)
    outside = tmp_path / "outside-module"
    outside.mkdir()
    (outside / "should-not-be-read.json").write_text(
        "{not json",
        encoding="utf-8",
    )
    project.rating_dir.mkdir(parents=True)
    link = project.rating_dir / "AnatQC"
    try:
        link.symlink_to(outside, target_is_directory=True)
    except OSError:
        pytest.skip("symlink creation is unavailable")

    scan = RatingService(project).scan_rating_records()

    assert not scan.records
    assert [(issue.path, issue.code) for issue in scan.errors] == [
        (link, "symlink")
    ]


def test_ratingfiles_root_symlink_is_rejected_for_scan_and_save(
    tmp_path: Path,
) -> None:
    project = _project(tmp_path)
    project.path.mkdir(parents=True)
    outside = tmp_path / "outside-rating-root"
    outside.mkdir()
    try:
        project.rating_dir.symlink_to(outside, target_is_directory=True)
    except OSError:
        pytest.skip("symlink creation is unavailable")

    scan = RatingService(project).scan_rating_records()

    assert [(issue.path, issue.code) for issue in scan.errors] == [
        (project.rating_dir, "symlink")
    ]
    with pytest.raises(RatingServiceError, match="symlink"):
        RatingService(project).save_rating(_rating())
    assert list(outside.iterdir()) == []


def test_save_rejects_symlinked_rater_directory_without_outside_write(
    tmp_path: Path,
) -> None:
    project = _project(tmp_path)
    module_dir = project.rating_dir / "AnatQC"
    module_dir.mkdir(parents=True)
    outside = tmp_path / "outside-rater"
    outside.mkdir()
    link = module_dir / "rater_1"
    try:
        link.symlink_to(outside, target_is_directory=True)
    except OSError:
        pytest.skip("symlink creation is unavailable")

    with pytest.raises(RatingServiceError, match="symlink"):
        RatingService(project).save_rating(_rating())

    assert list(outside.iterdir()) == []


def test_save_synchronizes_rating_and_new_directory_entries(
    tmp_path: Path,
    monkeypatch,
) -> None:
    project = _project(tmp_path)
    synced: list[Path] = []
    monkeypatch.setattr(
        "core.rating_service._fsync_directory",
        synced.append,
    )

    target = RatingService(project).save_rating(_rating())

    assert target.parent in synced
    assert project.path in synced


def test_scan_reports_directory_filename_body_mismatch(tmp_path: Path) -> None:
    project = _project(tmp_path)
    path = (
        project.rating_dir
        / "WrongModule"
        / "rater_1"
        / "AnatQC-rater_1-SUB001.json"
    )
    path.parent.mkdir(parents=True)
    path.write_text(
        json.dumps(_current_payload(_rating(easyqcid="SUB001"))),
        encoding="utf-8",
    )

    scan = RatingService(project).scan_rating_records()

    assert not scan.records
    assert len(scan.errors) == 1
    assert scan.errors[0].code == "path_identity_mismatch"


def test_canonical_records_aggregate_after_save_reload(tmp_path: Path) -> None:
    project = _project(tmp_path)
    service = RatingService(project)
    service.save_rating(_rating(easyqcid="001", score="Poor"))
    service.save_rating(_rating(easyqcid="002", score="Good"))

    subjects = pd.DataFrame(
        {"easyqcid": ["001", "002"], "site": ["A", "B"]}
    )
    result = service.aggregate_to_wide(service.load_all_ratings(), subjects)

    assert list(result["easyqcid"]) == ["001", "002"]
    assert list(result["AnatQC.rater_1.score1"]) == ["Poor", "Good"]


def test_save_leaves_the_module_snapshot_dict_passed_by_the_caller_untouched(
    tmp_path: Path,
) -> None:
    """Saving overlays the rating's values on the module snapshot; the snapshot
    dict itself must not be rewritten. The QC workflow hands its module template
    in as a dict on every save."""
    service = RatingService(_project(tmp_path))
    snapshot = deepcopy(_rating(score="Poor").to_legacy_dict())
    before = deepcopy(snapshot)

    path = service.save_rating(_rating(score="Good"), snapshot)

    saved = json.loads(path.read_text(encoding="utf-8"))
    assert saved["scores"]["1"]["value"] == "Good"
    assert snapshot == before


_CHANGED_OUTSIDE_MESSAGE = (
    "这个评分文件在打开之后被改过（可能是在外部编辑，或另一个窗口保存的），这次没有保存："
    "{path}。请关闭并重新打开质控窗口，或先刷新项目。"
)
_MOVED_PROJECT_MESSAGE = (
    "项目文件夹不在原来的位置：{path}。请在“项目管理”里重新导入，或把文件夹改回去"
)


def _edit_outside(path: Path, **changes: object) -> bytes:
    """Rewrite a rating file the way an editor outside EasyQC would."""

    edited = json.loads(path.read_text(encoding="utf-8"))
    edited.update(changes)
    path.write_text(json.dumps(edited, ensure_ascii=False), encoding="utf-8")
    return path.read_bytes()


def test_save_refuses_to_overwrite_a_rating_file_edited_outside_after_load(
    tmp_path: Path,
) -> None:
    project = _project(tmp_path)
    service = RatingService(project)
    path = service.save_rating(_rating(score="Good"))
    service.load_rating(path)
    edited_bytes = _edit_outside(path, notes="edited outside EasyQC")

    # A second attempt is refused the same way; it does not slip through.
    for _ in range(2):
        with pytest.raises(RatingIdentityConflictError) as exc_info:
            service.save_rating(_rating(score="Poor"))
        assert str(exc_info.value) == _CHANGED_OUTSIDE_MESSAGE.format(path=path)
        assert path.read_bytes() == edited_bytes

    # Reading the file again (reopen the window, or refresh) lifts the refusal.
    assert service.load_rating(path).notes == "edited outside EasyQC"
    assert service.save_rating(_rating(score="Poor")) == path
    saved = json.loads(path.read_text(encoding="utf-8"))
    assert saved["scores"]["1"]["value"] == "Poor"
    assert "edited outside" not in str(saved.get("notes"))


def test_own_saves_and_other_rating_files_are_not_taken_for_an_outside_edit(
    tmp_path: Path,
) -> None:
    project = _project(tmp_path)
    service = RatingService(project)
    current = _rating()
    other_case = _rating(easyqcid="SUB002-session-1")
    other_rater = _rating(rater="rater_2")
    current_path = service.save_rating(current)
    other_case_path = service.save_rating(other_case)
    other_rater_path = service.save_rating(other_rater)
    service.load_all_ratings()

    # Only the other case's file is edited outside.
    _edit_outside(other_case_path, notes="edited outside EasyQC")

    assert service.save_rating(_rating(score="Poor")) == current_path
    assert service.save_rating(_rating(score="Good")) == current_path
    assert service.save_rating(other_rater) == other_rater_path
    with pytest.raises(RatingIdentityConflictError) as exc_info:
        service.save_rating(other_case)
    assert str(exc_info.value) == _CHANGED_OUTSIDE_MESSAGE.format(path=other_case_path)

    saved = json.loads(current_path.read_text(encoding="utf-8"))
    assert saved["scores"]["1"]["value"] == "Good"
    assert other_rater_path.is_file()


def test_save_still_overwrites_a_file_this_process_never_read(tmp_path: Path) -> None:
    project = _project(tmp_path)
    target = canonical_rating_path(
        project.rating_dir,
        RatingIdentity("AnatQC", "rater_1", "SUB001-session-1"),
    )
    target.parent.mkdir(parents=True)
    target.write_text(
        json.dumps(_current_payload(_rating(score="Poor"))),
        encoding="utf-8",
    )

    assert RatingService(project).save_rating(_rating(score="Good")) == target
    saved = json.loads(target.read_text(encoding="utf-8"))
    assert saved["scores"]["1"]["value"] == "Good"


def test_reformatting_a_rating_file_outside_is_not_an_outside_edit(
    tmp_path: Path,
) -> None:
    project = _project(tmp_path)
    service = RatingService(project)
    path = service.save_rating(_rating(score="Good"))
    service.load_rating(path)
    reformatted = json.dumps(
        json.loads(path.read_text(encoding="utf-8")),
        sort_keys=True,
        indent=None,
        separators=(",", ":"),
    )
    path.write_text(reformatted, encoding="utf-8")

    assert service.save_rating(_rating(score="Poor")) == path
    saved = json.loads(path.read_text(encoding="utf-8"))
    assert saved["scores"]["1"]["value"] == "Poor"


def test_save_does_not_rebuild_a_project_folder_that_was_moved_away(
    tmp_path: Path,
) -> None:
    project = _project(tmp_path)
    service = RatingService(project)
    service.save_rating(_rating())
    old_path = project.path
    old_path.rename(old_path.with_name("easyqc_moved_away"))
    entries_before = sorted(tmp_path.rglob("*"))

    with pytest.raises(RatingIdentityConflictError) as exc_info:
        service.save_rating(_rating(score="Poor"))

    assert str(exc_info.value) == _MOVED_PROJECT_MESSAGE.format(path=old_path)
    assert not old_path.exists()
    assert sorted(tmp_path.rglob("*")) == entries_before


def test_first_save_is_refused_once_the_project_folder_moved_away(
    tmp_path: Path,
) -> None:
    """No rating saved yet in this session: loading the project is what makes
    the service know the folder."""

    project = _project(tmp_path)
    project.path.mkdir()
    service = RatingService(project)
    assert service.scan_rating_files() == []
    old_path = project.path
    old_path.rename(old_path.with_name("easyqc_moved_away"))

    with pytest.raises(RatingIdentityConflictError) as exc_info:
        service.save_rating(_rating())

    assert str(exc_info.value) == _MOVED_PROJECT_MESSAGE.format(path=old_path)
    assert not old_path.exists()
    assert sorted(tmp_path.iterdir()) == [old_path.with_name("easyqc_moved_away")]


def test_first_save_still_creates_a_project_folder_this_process_never_saw(
    tmp_path: Path,
) -> None:
    """A folder this process never saw cannot be one that moved away."""

    service = RatingService(_project(tmp_path))

    assert service.save_rating(_rating()).is_file()


@pytest.mark.parametrize("name", [".DS_Store", "Thumbs.db", "~$draft.json", "._draft.json"])
def test_scan_ignores_system_stray_files_in_the_rating_folder(tmp_path: Path, name: str) -> None:
    """R-10: OS and office scratch files must not block every rating in the project."""
    service = RatingService(_project(tmp_path))
    target = service.save_rating(_rating())
    stray = target.parent / name
    stray.write_bytes(b"system metadata")

    scan = service.scan_rating_records()

    assert [record.path for record in scan.records] == [target]
    assert scan.errors == []
    # Scanning neither deletes nor moves anything.
    assert stray.read_bytes() == b"system metadata"
    assert [rating.easyqcid for rating in service.load_all_ratings()] == ["SUB001-session-1"]


def test_scan_names_a_backup_copy_and_says_to_move_it_out(tmp_path: Path) -> None:
    """R-9: a backup copy next to a rating is refused by name, with the way out."""
    service = RatingService(_project(tmp_path))
    target = service.save_rating(_rating())
    copy = target.with_name(f"{target.stem} - 副本{target.suffix}")
    copy.write_bytes(target.read_bytes())

    scan = service.scan_rating_records()

    assert [record.path for record in scan.records] == [target]
    assert [(issue.path, issue.code) for issue in scan.errors] == [(copy, "filename")]
    with pytest.raises(RatingScanError) as exc_info:
        service.load_all_rating_records()
    message = str(exc_info.value)
    assert message.startswith("评分文件扫描失败：")
    assert str(copy) in message
    assert "请把它移出 RatingFiles（备份请放到别处）" in message
    assert "Rating scan failed" not in message


@pytest.mark.parametrize("relative", ["notes.json", "AnatQC/notes.json"])
def test_scan_names_a_stray_json_file_at_the_wrong_depth(tmp_path: Path, relative: str) -> None:
    """R-9: a JSON file at the wrong depth is named, with the way out."""
    service = RatingService(_project(tmp_path))
    target = service.save_rating(_rating())
    stray = service.project.rating_dir / relative
    stray.parent.mkdir(parents=True, exist_ok=True)
    stray.write_text("{}", encoding="utf-8")

    scan = service.scan_rating_records()

    assert [record.path for record in scan.records] == [target]
    assert [issue.code for issue in scan.errors] == ["path_depth"]
    assert scan.errors[0].message == (
        f"评分目录里有不认识的文件：{stray}。请把它移出 RatingFiles（备份请放到别处）"
    )


def test_scan_still_reports_a_symlink_named_like_a_system_scratch_file(tmp_path: Path) -> None:
    """R-10: only a plain scratch file is skipped; a link with that name is still an error."""
    service = RatingService(_project(tmp_path))
    target = service.save_rating(_rating())
    outside = tmp_path / "outside.json"
    outside.write_text("{not json", encoding="utf-8")
    link = target.parent / "._draft.json"
    try:
        link.symlink_to(outside)
    except OSError:
        pytest.skip("symlink creation is unavailable")

    scan = service.scan_rating_records()

    assert [record.path for record in scan.records] == [target]
    assert [(issue.path, issue.code) for issue in scan.errors] == [(link, "symlink")]
