import json
import os
from pathlib import Path

import pandas as pd
import pytest

from core.rating_service import RatingService
from models.project import Project
from models.qcmodule import QCModule
from models.rating import Rating


def _project(project_dir: Path) -> Project:
    return Project("SAMPLE", project_dir)


def _synthetic_rating(
    module_name: str,
    rater: str,
    easyqcid: str,
    score1: str,
    score2: str,
    tag1: bool,
) -> Rating:
    return Rating.from_legacy_dict(
        {
            "name": module_name,
            "label": module_name,
            "rater": rater,
            "easyqcid": easyqcid,
            "scores": {
                "1": {"label": "overall", "num": "1-5", "num_": "1,2,3,4,5", "value": score1},
                "2": {"label": "artifact", "num": "1-3", "num_": "1,2,3", "value": score2},
            },
            "tags": {
                "1": {"label": "needs_review", "value": tag1},
            },
            "notes": f"{module_name}/{rater}/{easyqcid}",
            "code": "freeview $image",
            "code_exe": {"1": "freeview /tmp/example.nii.gz"},
            "interper": "shell",
            "control": True,
            "select_filter": None,
            "showing": True,
        }
    )


def test_rating_service_scans_and_validates_fixture(sample_project_dir: Path) -> None:
    service = RatingService(_project(sample_project_dir))
    files = service.scan_rating_files()

    assert len(files) == 1
    assert service.validate_rating_file(files[0])


def test_rating_service_rejects_mismatched_directory(tmp_path, fixtures_dir: Path) -> None:
    bad_dir = tmp_path / "easyqc_SAMPLE" / "RatingFiles" / "other" / "rater1"
    bad_dir.mkdir(parents=True)
    source = (
        fixtures_dir
        / "sample_ratings"
        / "example"
        / "rater1"
        / "example-rater1-SUB001.json"
    )
    target = bad_dir / source.name
    target.write_text(source.read_text(encoding="utf-8"), encoding="utf-8")

    assert not RatingService(_project(tmp_path / "easyqc_SAMPLE")).validate_rating_file(target)


def test_rating_service_loads_rating_and_builds_dict(sample_project_dir: Path) -> None:
    service = RatingService(_project(sample_project_dir))
    rating = service.load_all_ratings()[0]

    assert rating.module_name == "example"
    assert rating.scores["1"] == "Good"
    assert service.build_rating_dict([rating])["SUB001"]["example-rater1"]["name"] == "example"


def test_rating_service_aggregate_matches_legacy_wide_shape(sample_project_dir: Path) -> None:
    service = RatingService(_project(sample_project_dir))
    subjects = pd.read_csv(sample_project_dir / "Table" / "easyqc_all.csv")

    result = service.aggregate_to_wide(service.load_all_ratings(), subjects)

    assert result.loc[0, "easyqcid"] == "SUB001"
    assert result.loc[0, "example.rater1.score1"] == "Good"
    assert result.loc[0, "example.rater1.tag1"] is True
    assert "example.rater1.code" not in result.columns


def test_rating_service_handles_multi_module_multi_rater_synthetic_project(tmp_path) -> None:
    project = Project("PRESSURE", tmp_path / "easyqc_PRESSURE")
    service = RatingService(project)
    subject_ids = [f"SUB{index:03d}" for index in range(30)]
    subjects = pd.DataFrame(
        {
            "easyqcid": subject_ids,
            "site": [f"site{index % 3}" for index in range(len(subject_ids))],
        }
    )
    modules = ["Anat", "Rest", "Surface"]
    raters = ["r1", "r2", "r3"]

    for subject_index, easyqcid in enumerate(subject_ids):
        for module_index, module_name in enumerate(modules):
            for rater_index, rater in enumerate(raters):
                service.save_rating(
                    _synthetic_rating(
                        module_name,
                        rater,
                        easyqcid,
                        score1=str((subject_index + module_index + rater_index) % 5 + 1),
                        score2=str(subject_index % 3 + 1),
                        tag1=(subject_index + module_index) % 2 == 0,
                    )
                )

    replacement = service.save_rating(
        _synthetic_rating("Anat", "r1", "SUB000", score1="5", score2="3", tag1=True)
    )

    files_for_replaced_rating = list(
        (project.rating_dir / "Anat" / "r1").glob("Anat-r1-SUB000.json")
    )
    ratings = service.load_all_ratings()
    result = service.aggregate_to_wide(ratings, subjects)

    assert files_for_replaced_rating == [replacement]
    assert len(ratings) == len(subject_ids) * len(modules) * len(raters)
    assert len(result) == len(subject_ids)
    assert {
        "Anat.r1.score1",
        "Rest.r2.score1",
        "Surface.r3.score2",
        "Surface.r3.tag1",
    }.issubset(result.columns)
    assert not any(".code" in column or ".code_exe" in column for column in result.columns)
    assert result.loc[result["easyqcid"] == "SUB000", "Anat.r1.score1"].iloc[0] == "5"
    assert result.loc[result["easyqcid"] == "SUB010", "Rest.r2.score1"].iloc[0] == "3"
    assert result.loc[result["easyqcid"] == "SUB010", "site"].iloc[0] == "site1"


def test_rating_service_loads_current_gui_state(sample_project_dir: Path) -> None:
    service = RatingService(_project(sample_project_dir))
    subjects = pd.read_csv(sample_project_dir / "Table" / "easyqc_all.csv")

    state = service.load_state(subjects)

    assert len(state.ratings) == 1
    assert state.rating_dict["SUB001"]["example-rater1"]["scores"]["1"]["value"] == "Good"
    assert state.qctable.loc[0, "easyqcid"] == "SUB001"
    assert state.qctable.loc[0, "example.rater1.score1"] == "Good"
    assert state.original_table.loc[0, "filename"] == "example-rater1-SUB001.json"
    assert state.original_table.loc[0, "filepath"].endswith(".json")
    assert (
        state.original_wide_table.loc[0, "example.rater1.filename"]
        == "example-rater1-SUB001.json"
    )


def test_rating_service_saved_json_is_readable_by_current_loader(
    tmp_path,
    fixtures_dir: Path,
) -> None:
    settings = json.loads((fixtures_dir / "sample_settings.json").read_text(encoding="utf-8"))
    module = QCModule.from_legacy_dict(settings["qcmodule"]["1"])
    rating = Rating.from_module(module)
    service = RatingService(Project("SAMPLE", tmp_path / "easyqc_SAMPLE"))
    saved_path = service.save_rating(rating)

    # P2-D: ProjectManager removed; verify the saved JSON is readable through
    # the Core persistence boundary rather than the pure model.
    reloaded = service.load_rating(saved_path)
    assert reloaded.module_name == "example"
    # Score values remain raw strings in the full module snapshot.
    score1 = reloaded.scores.get("1") or reloaded.module_payload.get("scores", {}).get("1", {})
    val = score1.get("value") if isinstance(score1, dict) else score1
    assert val == "Good"


def test_merge_subjects_with_rating_wide_coerces_numeric_easyqcid_on_both_sides() -> None:
    """BUG-4: subjects.easyqcid that pandas reads as integer (common for
    numeric-looking IDs like 1, 2, 3) must still join the str-typed rating
    side. Previously only the rating/wide side was str-coerced, so the left
    merge silently dropped all rating values to NaN."""
    service = RatingService(_project(Path("/tmp/nonexistent")))  # service unused for merge
    rating_wide = pd.DataFrame(
        {
            "easyqcid": ["1", "2", "3"],  # str (rating side is always str)
            "Anat.r1.score1": ["Good", "Fair", "Poor"],
            "Anat.r1.tag1": [False, True, False],
        }
    )
    # subjects read from CSV with numeric IDs become int64 — the latent bug
    subjects = pd.DataFrame(
        {
            "easyqcid": pd.array([1, 2, 3], dtype="int64"),
            "site": ["a", "b", "c"],
        }
    )

    result = service.merge_subjects_with_rating_wide(rating_wide, subjects)

    assert list(result["easyqcid"]) == ["1", "2", "3"]
    assert list(result["Anat.r1.score1"]) == ["Good", "Fair", "Poor"]
    assert not result["Anat.r1.score1"].isna().any(), "rating values must not be NaN after join"


def test_merge_subjects_with_rating_wide_result_easyqcid_is_string_typed() -> None:
    """The merged result's easyqcid column must be string-typed (downstream
    consumers and re-merges rely on str identity)."""
    service = RatingService(_project(Path("/tmp/nonexistent")))
    rating_wide = pd.DataFrame({"easyqcid": ["10", "20"], "M.r.score1": ["1", "2"]})
    subjects = pd.DataFrame({"easyqcid": pd.array([10, 20], dtype="int64")})

    result = service.merge_subjects_with_rating_wide(rating_wide, subjects)

    assert result["easyqcid"].dtype == object
    assert all(isinstance(v, str) for v in result["easyqcid"])


def test_rating_save_writes_schema_version(tmp_path) -> None:
    """A canonical rating JSON carries schema_version=3.

    schema_version is metadata layered on top of the module snapshot; module
    fields the input carried are preserved unchanged (snapshot semantics)."""
    project = Project("SAMPLE", tmp_path / "easyqc_SAMPLE")
    service = RatingService(project)
    rating = _synthetic_rating("example", "r1", "SUB001", "5", "1", True)

    saved_path = service.save_rating(rating)

    payload = json.loads(saved_path.read_text(encoding="utf-8"))
    assert payload["schema_version"] == 3
    # module identity + the fields the input carried are preserved
    assert payload["name"] == "example"
    assert payload["rater"] == "r1"
    assert payload["easyqcid"] == "SUB001"
    assert payload["scores"]["1"]["value"] == "5"


def test_rating_save_never_preserves_an_undefined_future_schema_version(
    tmp_path,
) -> None:
    """Current writers emit only the schema they implement."""

    project = Project("SAMPLE", tmp_path / "easyqc_SAMPLE")
    service = RatingService(project)
    rating = _synthetic_rating(
        "example",
        "r1",
        "SUB001",
        "5",
        "1",
        True,
    )
    assert rating.module_payload is not None
    rating.module_payload["schema_version"] = 99

    saved_path = service.save_rating(rating)

    payload = json.loads(saved_path.read_text(encoding="utf-8"))
    assert payload["schema_version"] == 3


def test_long_table_to_wide_rejects_duplicate_identity() -> None:
    """P3-A / F-AGG-4: aggfunc='first' silently collapses duplicate
    (easyqcid, module, rater) tuples. F-RAT-3 guarantees one file per identity,
    so a duplicate means the invariant is broken (filesystem dirty, bug, etc).
    Fail loud instead of silently dropping data."""
    service = RatingService(_project(Path("/tmp/nonexistent")))
    long_df = pd.DataFrame({
        "easyqcid": ["SUB001", "SUB001"],   # same subject
        "module_name": ["Anat", "Anat"],   # same module
        "rater": ["r1", "r1"],             # same rater -> duplicate identity
        "score1": ["Good", "Poor"],
    })

    import pytest
    with pytest.raises(ValueError) as exc:
        service.long_table_to_wide(long_df)
    assert "SUB001" in str(exc.value)


def test_long_table_to_wide_allows_distinct_raters_same_subject() -> None:
    """P3-A: same subject + module but different raters is legitimate (two
    raters score the same image). Must NOT raise."""
    service = RatingService(_project(Path("/tmp/nonexistent")))
    long_df = pd.DataFrame({
        "easyqcid": ["SUB001", "SUB001"],
        "module_name": ["Anat", "Anat"],
        "rater": ["r1", "r2"],   # different raters -> distinct identities
        "score1": ["Good", "Poor"],
    })

    wide = service.long_table_to_wide(long_df)

    assert "Anat.r1.score1" in wide.columns
    assert "Anat.r2.score1" in wide.columns


def test_professional_long_results_allowlists_orders_and_detaches() -> None:
    service = RatingService(_project(Path("/tmp/nonexistent")))
    source = pd.DataFrame(
        {
            "tag10": [True, False],
            "score10": ["10", None],
            "easyqcid": ["SUB001", "SUB002"],
            "score2label": ["must not leak", "must not leak"],
            "score2": ["2", "3"],
            "tag2label": ["must not leak", "must not leak"],
            "tag2": [False, True],
            "module_name": ["Anat", "Dwi"],
            "rater": ["r1", "r2"],
            "notes": ["review", None],
            "time": ["2026-08-06 01:00:00", None],
            "filename": ["rating-a.json", "rating-b.json"],
            "filepath": ["/private/a.json", "/private/b.json"],
            "schema_version": [3, 3],
            "code": ["mrview $image", "freeview $image"],
            "code_exe": ["mrview /private/image", "freeview /private/image"],
            "label": ["Structural", "Diffusion"],
            "module_payload": [{"private": "a"}, {"private": "b"}],
        },
        index=[17, 4],
    )
    original = source.copy(deep=True)

    result = service.professional_long_results(source)

    assert result.columns.tolist() == [
        "easyqcid",
        "module_name",
        "rater",
        "score2",
        "score10",
        "tag2",
        "tag10",
        "notes",
        "time",
    ]
    assert result.index.tolist() == [17, 4]
    assert pd.isna(result.loc[4, "score10"])
    assert not {
        "score2label",
        "tag2label",
        "filename",
        "filepath",
        "schema_version",
        "code",
        "code_exe",
        "label",
        "module_payload",
    }.intersection(result.columns)
    result.loc[17, "score2"] = "changed"
    assert source.loc[17, "score2"] == "2"
    pd.testing.assert_frame_equal(source, original)


def test_attach_master_columns_to_long_carries_one_rating_through() -> None:
    professional_long = pd.DataFrame(
        {
            "easyqcid": ["SUB001"],
            "module_name": ["Anat"],
            "rater": ["r1"],
            "score1": ["Good"],
            "notes": ["review"],
            "time": ["2026-08-06 01:00:00"],
        }
    )
    master = pd.DataFrame(
        {
            "easyqcid": ["SUB001"],
            "site": ["A"],
            "image": ["/data/sub001.nii.gz"],
        }
    )

    result = RatingService.attach_master_columns_to_long(
        professional_long,
        master,
    )

    assert result.columns.tolist() == [
        "easyqcid",
        "site",
        "image",
        "module_name",
        "rater",
        "score1",
        "notes",
        "time",
    ]
    assert result.to_dict("records") == [
        {
            "easyqcid": "SUB001",
            "site": "A",
            "image": "/data/sub001.nii.gz",
            "module_name": "Anat",
            "rater": "r1",
            "score1": "Good",
            "notes": "review",
            "time": "2026-08-06 01:00:00",
        }
    ]


def test_attach_master_columns_to_long_preserves_full_schema_collisions_and_rows() -> None:
    professional_long = pd.DataFrame(
        {
            "easyqcid": ["SUB001", "SUB001", "SUB002"],
            "module_name": ["Anat", "Dwi", "Anat"],
            "rater": ["r1", "r2", "r1"],
            "score2": ["Good", "Pass", "Fair"],
            "score10": ["A", "B", "C"],
            "tag2": [True, False, True],
            "notes": ["first", "second", "third"],
            "time": ["t1", "t2", "t3"],
        }
    )
    master = pd.DataFrame(
        {
            "easyqcid": ["SUB001", "SUB002", "SUB003"],
            "site": ["A", "B", "unrated"],
            "notes": ["master note 1", "master note 2", "unused"],
            "master.notes": ["source 1", "source 2", "unused"],
            "score2": [20, 30, 40],
        }
    )

    result = RatingService.attach_master_columns_to_long(professional_long, master)

    assert result.columns.tolist() == [
        "easyqcid",
        "site",
        "master.notes",
        "master.master.notes",
        "master.score2",
        "module_name",
        "rater",
        "score2",
        "score10",
        "tag2",
        "notes",
        "time",
    ]
    assert result[["easyqcid", "site"]].to_dict("records") == [
        {"easyqcid": "SUB001", "site": "A"},
        {"easyqcid": "SUB001", "site": "A"},
        {"easyqcid": "SUB002", "site": "B"},
    ]
    assert result["master.notes"].tolist() == [
        "master note 1",
        "master note 1",
        "master note 2",
    ]
    assert result["master.master.notes"].tolist() == [
        "source 1",
        "source 1",
        "source 2",
    ]
    assert "SUB003" not in result["easyqcid"].tolist()


def test_attach_master_columns_to_long_empty_ratings_retains_complete_schema() -> None:
    professional_long = pd.DataFrame(
        {
            "easyqcid": pd.Series(dtype="string"),
            "module_name": pd.Series(dtype="string"),
            "rater": pd.Series(dtype="string"),
            "notes": pd.Series(dtype="string"),
            "time": pd.Series(dtype="string"),
        }
    )
    master = pd.DataFrame(
        {
            "easyqcid": ["SUB001"],
            "site": ["A"],
            "notes": ["master note"],
        }
    )

    result = RatingService.attach_master_columns_to_long(professional_long, master)

    assert result.empty
    assert result.columns.tolist() == [
        "easyqcid",
        "site",
        "master.notes",
        "module_name",
        "rater",
        "notes",
        "time",
    ]


@pytest.mark.parametrize("invalid_input", [None, [], {}])
def test_attach_master_columns_to_long_rejects_non_dataframes(invalid_input) -> None:
    valid_long = pd.DataFrame({"easyqcid": ["SUB001"]})
    valid_master = pd.DataFrame({"easyqcid": ["SUB001"]})

    with pytest.raises(TypeError, match="DataFrame"):
        RatingService.attach_master_columns_to_long(invalid_input, valid_master)
    with pytest.raises(TypeError, match="DataFrame"):
        RatingService.attach_master_columns_to_long(valid_long, invalid_input)


def test_attach_master_columns_to_long_rejects_duplicate_master_columns() -> None:
    professional_long = pd.DataFrame({"easyqcid": ["SUB001"]})
    master = pd.DataFrame(
        [["SUB001", "A", "duplicate"]],
        columns=["easyqcid", "site", "site"],
    )

    with pytest.raises(ValueError, match="重复|duplicate"):
        RatingService.attach_master_columns_to_long(professional_long, master)


@pytest.mark.parametrize(
    "professional_long, master, message",
    [
        (
            pd.DataFrame({"module_name": ["Anat"]}),
            pd.DataFrame({"easyqcid": ["SUB001"]}),
            "easyqcid",
        ),
        (
            pd.DataFrame({"easyqcid": ["SUB001"]}),
            pd.DataFrame({"site": ["A"]}),
            "easyqcid",
        ),
        (
            pd.DataFrame({"easyqcid": ["SUB001"]}),
            pd.DataFrame({"easyqcid": ["  "]}),
            "为空|blank",
        ),
        (
            pd.DataFrame({"easyqcid": ["SUB001"]}),
            pd.DataFrame({"easyqcid": [pd.NA]}),
            "为空|blank",
        ),
        (
            pd.DataFrame({"easyqcid": ["SUB001"]}),
            pd.DataFrame(
                {"easyqcid": pd.Series([["SUB001"]], dtype=object)}
            ),
            "标量|scalar",
        ),
        (
            pd.DataFrame({"easyqcid": ["SUB001"]}),
            pd.DataFrame({"easyqcid": ["SUB001", "SUB001"]}),
            "重复|duplicate",
        ),
        (
            pd.DataFrame({"easyqcid": ["SUB001"]}),
            pd.DataFrame({"easyqcid": [" SUB001 ", "SUB001"]}),
            "重复|duplicate",
        ),
        (
            pd.DataFrame({"easyqcid": ["  "]}),
            pd.DataFrame({"easyqcid": ["SUB001"]}),
            "为空|blank",
        ),
        (
            pd.DataFrame(
                {"easyqcid": pd.Series([["SUB001"]], dtype=object)}
            ),
            pd.DataFrame({"easyqcid": ["SUB001"]}),
            "标量|scalar",
        ),
    ],
)
def test_attach_master_columns_to_long_rejects_invalid_identity_contract(
    professional_long: pd.DataFrame,
    master: pd.DataFrame,
    message: str,
) -> None:
    with pytest.raises(ValueError, match=message):
        RatingService.attach_master_columns_to_long(professional_long, master)


def test_attach_master_columns_to_long_omits_ratings_outside_current_master() -> None:
    professional_long = pd.DataFrame(
        {
            "easyqcid": ["ORPHAN"],
            "module_name": ["Anat"],
            "rater": ["r1"],
            "score1": ["Good"],
            "notes": ["retained on disk"],
            "time": ["2026-08-06 07:00:00"],
        }
    )
    master = pd.DataFrame(
        {
            "easyqcid": ["SUB001"],
            "site": ["A"],
        }
    )

    result = RatingService.attach_master_columns_to_long(professional_long, master)

    assert result.empty
    assert result.columns.tolist() == [
        "easyqcid",
        "site",
        "module_name",
        "rater",
        "score1",
        "notes",
        "time",
    ]


def test_attach_master_columns_to_long_detaches_and_does_not_mutate_inputs() -> None:
    professional_long = pd.DataFrame(
        {
            "easyqcid": [" SUB001 "],
            "module_name": ["Anat"],
            "rater": ["r1"],
            "score1": ["Good"],
        },
        index=[7],
    )
    master = pd.DataFrame(
        {"easyqcid": ["SUB001"], "site": ["A"]},
        index=[11],
    )
    original_long = professional_long.copy(deep=True)
    original_master = master.copy(deep=True)

    result = RatingService.attach_master_columns_to_long(professional_long, master)
    result.loc[result.index[0], "site"] = "changed"
    result.loc[result.index[0], "score1"] = "changed"

    pd.testing.assert_frame_equal(professional_long, original_long)
    pd.testing.assert_frame_equal(master, original_master)
    assert result.loc[result.index[0], "easyqcid"] == "SUB001"
    assert professional_long.loc[7, "score1"] == "Good"
    assert master.loc[11, "site"] == "A"


def test_professional_long_results_empty_has_typed_identity_fact_columns() -> None:
    service = RatingService(_project(Path("/tmp/nonexistent")))

    result = service.professional_long_results(pd.DataFrame())

    assert result.empty
    assert result.columns.tolist() == [
        "easyqcid",
        "module_name",
        "rater",
        "notes",
        "time",
    ]
    assert all(isinstance(result[column].dtype, pd.StringDtype) for column in result)


def test_professional_long_results_accepts_repeated_component_with_unique_identity() -> None:
    service = RatingService(_project(Path("/tmp/nonexistent")))
    source = pd.DataFrame(
        {
            "easyqcid": ["SUB001", "SUB001", "SUB001"],
            "module_name": ["Anat", "Anat", "Dwi"],
            "rater": ["r1", "r2", "r1"],
            "score1": ["good", "fair", "pass"],
        }
    )

    result = service.professional_long_results(source)

    assert result[["easyqcid", "module_name", "rater"]].to_dict("records") == [
        {"easyqcid": "SUB001", "module_name": "Anat", "rater": "r1"},
        {"easyqcid": "SUB001", "module_name": "Anat", "rater": "r2"},
        {"easyqcid": "SUB001", "module_name": "Dwi", "rater": "r1"},
    ]
    assert result["notes"].isna().all()
    assert result["time"].isna().all()


@pytest.mark.parametrize(
    "source, message",
    [
        (
            pd.DataFrame(
                {"module_name": ["Anat"], "rater": ["r1"], "score1": ["good"]}
            ),
            "easyqcid",
        ),
        (
            pd.DataFrame(
                {
                    "easyqcid": ["SUB001"],
                    "module_name": ["  "],
                    "rater": ["r1"],
                }
            ),
            "module_name.*为空",
        ),
    ],
)
def test_professional_long_results_rejects_missing_or_blank_identity(
    source: pd.DataFrame,
    message: str,
) -> None:
    service = RatingService(_project(Path("/tmp/nonexistent")))

    with pytest.raises(ValueError, match=message):
        service.professional_long_results(source)


def test_professional_long_results_rejects_duplicate_composite_identity() -> None:
    service = RatingService(_project(Path("/tmp/nonexistent")))
    source = pd.DataFrame(
        {
            "easyqcid": [" SUB001 ", "SUB001"],
            "module_name": ["Anat", "Anat"],
            "rater": ["r1", "r1"],
            "score1": ["good", "poor"],
        }
    )

    with pytest.raises(ValueError, match="SUB001.*Anat.*r1|重复"):
        service.professional_long_results(source)


def test_professional_long_results_rejects_non_dataframe_input() -> None:
    service = RatingService(_project(Path("/tmp/nonexistent")))

    with pytest.raises(TypeError, match="DataFrame"):
        service.professional_long_results([])  # type: ignore[arg-type]


def test_professional_long_results_rejects_non_scalar_identity() -> None:
    service = RatingService(_project(Path("/tmp/nonexistent")))
    source = pd.DataFrame(
        {
            "easyqcid": pd.Series([["SUB001"]], dtype=object),
            "module_name": ["Anat"],
            "rater": ["r1"],
        }
    )

    with pytest.raises(ValueError, match="身份值必须是标量"):
        service.professional_long_results(source)


def test_merge_subjects_with_rating_wide_drops_only_the_rating_viewer_command_columns() -> None:
    """The viewer command columns of the rating side (fields ``code`` and
    ``code_exe``, judged by the last dot-separated segment) are dropped. Columns
    of the master list are kept whatever their name: a substring test on
    ``.code`` used to drop such subject fields."""
    service = RatingService(_project(Path("/tmp/nonexistent")))
    rating_wide = pd.DataFrame(
        {
            "easyqcid": ["SUB001"],
            "Anat.r1.code": ["freeview $image"],
            "Anat.r1.code_exe": ["freeview /tmp/a.nii.gz"],
            "Anat.r1.score1": ["Good"],
        }
    )
    subjects = pd.DataFrame(
        {"easyqcid": ["SUB001"], "visit.code": ["V1"], "scan.code_exe": ["x"]}
    )

    result = service.merge_subjects_with_rating_wide(rating_wide, subjects)

    assert result.columns.tolist() == [
        "easyqcid",
        "Anat.r1.score1",
        "visit.code",
        "scan.code_exe",
    ]
    assert result["Anat.r1.score1"].tolist() == ["Good"]
    assert result["visit.code"].tolist() == ["V1"]
    assert result["scan.code_exe"].tolist() == ["x"]


def test_aggregate_to_wide_keeps_master_list_dot_code_columns(tmp_path) -> None:
    """End to end: a master-list column such as ``visit.code`` survives the merge
    with the rating wide table; the rating side's viewer command columns do not."""
    service = RatingService(_project(tmp_path / "easyqc_SAMPLE"))
    service.save_rating(_synthetic_rating("Anat", "r1", "SUB001", "5", "1", True))
    subjects = pd.DataFrame(
        {"easyqcid": ["SUB001", "SUB002"], "visit.code": ["V1", "V2"], "site": ["a", "b"]}
    )

    result = service.aggregate_to_wide(service.load_all_ratings(), subjects)

    assert result["visit.code"].tolist() == ["V1", "V2"]
    assert result.loc[0, "Anat.r1.score1"] == "5"
    assert "Anat.r1.code" not in result.columns
    assert "Anat.r1.code_exe" not in result.columns


def test_all_empty_column_is_left_out_of_the_wide_and_merged_tables() -> None:
    """Intentional (D39-B): a column no rating has filled (``notes`` here) is
    absent from the wide table and from the merged result. Passing
    ``dropna=False`` to ``pivot_table`` would keep it, but it also fans the
    columns out to every module x rater pair, pairs without any rating included,
    and keeps every other all-empty field column; the results page would fill
    with empty columns for little gain."""
    service = RatingService(_project(Path("/tmp/nonexistent")))
    long_df = pd.DataFrame(
        {
            "easyqcid": ["SUB001", "SUB002"],
            "module_name": ["Anat", "Anat"],
            "rater": ["r1", "r1"],
            "score1": ["Good", "Fair"],
            "notes": [None, None],
        }
    )
    subjects = pd.DataFrame({"easyqcid": ["SUB001", "SUB002"]})

    wide = service.long_table_to_wide(long_df)
    result = service.merge_subjects_with_rating_wide(wide, subjects)

    assert wide.columns.tolist() == ["easyqcid", "Anat.r1.score1"]
    assert result.columns.tolist() == ["easyqcid", "Anat.r1.score1"]


def _write_ratings(tmp_path, count: int = 3):
    project = Project(name="Sample", path=tmp_path / "easyqc_Sample")
    project.path.mkdir()
    service = RatingService(project)
    for index in range(count):
        service.save_rating(
            Rating("Anat", "r1", f"S{index}", {"1": "2"}, {"1": False}, notes="n"),
            {"name": "Anat", "label": "Anat", "scores": {"1": {"label": "Q", "num_": "1,2,3"}},
             "tags": {"1": {"label": "T"}}},
        )
    return project


def test_loading_again_reads_only_the_files_that_changed(tmp_path, monkeypatch) -> None:
    import core.rating_service as rating_service_module

    project = _write_ratings(tmp_path)
    subjects = pd.DataFrame({"easyqcid": ["S0", "S1", "S2"]})
    read = []
    real = rating_service_module._load_rating_file
    monkeypatch.setattr(
        rating_service_module, "_load_rating_file", lambda path: read.append(path.name) or real(path)
    )
    cache = rating_service_module.RatingRecordCache()

    def load():
        read.clear()
        return RatingService(project, record_cache=cache).load_state(subjects)

    first = load()
    assert len(read) == 3
    again = load()
    assert read == []
    pd.testing.assert_frame_equal(first.qctable, again.qctable)

    RatingService(project).save_rating(
        Rating("Anat", "r1", "S1", {"1": "3"}, {"1": True}),
        {"name": "Anat", "label": "Anat", "scores": {"1": {"label": "Q", "num_": "1,2,3"}},
         "tags": {"1": {"label": "T"}}},
    )
    changed = load()
    assert [name for name in read if "S1" in name] and not [n for n in read if "S1" not in n]
    assert changed.qctable.set_index("easyqcid")["Anat.r1.score1"].tolist() == ["2", "3", "2"]
    uncached = RatingService(project).load_state(subjects)
    pd.testing.assert_frame_equal(changed.qctable, uncached.qctable)
    pd.testing.assert_frame_equal(changed.original_table, uncached.original_table)

    next(project.rating_dir.rglob("*S2.json")).unlink()
    assert load().qctable.set_index("easyqcid")["Anat.r1.score1"].isna().tolist() == [False, False, True]


def test_a_cached_rating_file_that_becomes_invalid_or_a_link_is_still_reported(tmp_path) -> None:
    from core.rating_service import RatingRecordCache

    project = _write_ratings(tmp_path)
    cache = RatingRecordCache()
    service = RatingService(project, record_cache=cache)
    assert not service.scan_rating_records().errors
    target = next(project.rating_dir.rglob("*S1.json"))
    text = target.read_text(encoding="utf-8")
    target.write_text(text[:-5], encoding="utf-8")
    (issue,) = service.scan_rating_records().errors
    assert issue.path == target
    target.write_text(text, encoding="utf-8")
    assert not service.scan_rating_records().errors
    if os.name == "posix":
        outside = tmp_path / "elsewhere.json"
        target.rename(outside)
        target.symlink_to(outside)
        (issue,) = service.scan_rating_records().errors
        assert issue.code == "symlink"
