"""The code templates that come with EasyQC."""

from __future__ import annotations

from pathlib import Path

import pytest

from core.builtin_templates import BUILTIN_TEMPLATES, READ_FROM_BIDS, builtin_templates
from core.list_generator import COLUMN_CODE, LIST_CODE, run_list_generator


def _dataset(root: Path, *files: str) -> Path:
    for name in files:
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.touch()
    return root


def _run(root: Path, constant: str = "BIDS_ROOT"):
    return run_list_generator(
        READ_FROM_BIDS, {constant: str(root)}, cwd=root
    )


def test_built_in_templates_are_usable_and_in_english() -> None:
    assert builtin_templates(LIST_CODE) == (READ_FROM_BIDS,)
    assert builtin_templates(COLUMN_CODE) == ()
    for scripts in BUILTIN_TEMPLATES.values():
        assert len({script.name.casefold() for script in scripts}) == len(scripts)
        for script in scripts:
            assert script.named(script.name, script.description) == script
            compile(script.code, script.name, "exec")
            assert (script.code + script.name + script.description).isascii()


def test_read_from_bids_makes_one_row_per_nifti_file(tmp_path: Path) -> None:
    root = _dataset(
        tmp_path / "BIDS",
        "sub-10/anat/sub-10_T1w.nii.gz",
        "sub-2/anat/sub-2_T1w.nii.gz",
        "sub-2/anat/sub-2_T2w.nii",
        "sub-2/anat/sub-2_T1w.json",
        "sub-2/func/sub-2_task-rest_bold.nii.gz",
        "sub-3/ses-02/func/sub-3_ses-02_task-rest_run-2_bold.nii.gz",
        "sub-3/ses-02/dwi/sub-3_ses-02_dwi.nii.gz",
    )
    result = _run(root, "bids_dir")
    assert result.ok, result.error
    table = result.frame
    assert list(table.columns) == [
        "easyqcid", "sub", "task", "ses", "run",
        "suffix", "ext", "mod", "path2file", "filename",
    ]
    assert list(table["easyqcid"]) == [
        "2_anat01", "2_anat02", "2_rest01", "3_02_dwi01", "3_02_rest02", "10_anat01",
    ]
    row = table.set_index("easyqcid").loc["3_02_rest02"]
    assert (row["mod"], row["suffix"], row["ext"]) == ("func", "bold", "nii.gz")
    assert row["path2file"] == "sub-3/ses-02/func"
    assert row["filename"] == "sub-3_ses-02_task-rest_run-2_bold.nii.gz"
    assert table.set_index("easyqcid").loc["2_anat01", "task"] == ""
    assert "6 NIfTI files" in result.output


@pytest.mark.parametrize(
    ("files", "message"),
    (
        ((), "No NIfTI files"),
        (("sub-01/anat/scan_T1w.nii.gz",), "scan is not a key-value field"),
        (("sub-01/func/sub-01_run-1_dwi.nii.gz", "sub-01/dwi/sub-01_run-01_dwi.nii.gz"),
         "Repeated easyqcid"),
        (("sub-01/anat/sub-01_mod-x_T1w.nii.gz",), "the name of a fixed column"),
    ),
)
def test_read_from_bids_says_what_is_wrong(tmp_path: Path, files, message: str) -> None:
    root = _dataset(tmp_path / "BIDS", *files)
    root.mkdir(exist_ok=True)
    result = _run(root)
    assert not result.ok and result.frame is None
    assert message in result.error


def test_read_from_bids_asks_for_the_constant(tmp_path: Path) -> None:
    result = _run(tmp_path, "DATA_ROOT")
    assert not result.ok
    assert "Add the constant BIDS_ROOT" in result.error
