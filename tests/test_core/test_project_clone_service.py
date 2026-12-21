"""Project cloning: options, preview, atomic publication and source safety."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
from collections import Counter
from contextlib import contextmanager
from pathlib import Path

import pandas as pd
import pytest

from core import project_clone_service as clone_service
from core.project_clone_service import (
    ProjectCloneError,
    ProjectCloneOptions,
    ProjectCloneService,
)
from core.project_service import ProjectService
from core.rating_write_lock import rating_write_lock
from core.table_service import TableService

FILTER = {
    "schema_version": 1,
    "group_join": "all",
    "groups": [
        {
            "group_id": "group-1",
            "join": "all",
            "conditions": [
                {
                    "column": "site",
                    "operator": "==",
                    "value": "A",
                    "condition_id": "filter-1",
                    "enabled": True,
                }
            ],
        }
    ],
}


def _tree_digest(root: Path) -> dict[str, str]:
    return {
        str(path.relative_to(root)): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(root.rglob("*"))
        if path.is_file()
    }


@pytest.fixture()
def source(tmp_path):
    service = ProjectService(tmp_path / "projects.json")
    project = service.create("SRC", tmp_path / "data")
    service.set_constant("subjects_dir", str(tmp_path / "data"))
    # An absolute path on this platform: "/definitely/not/here/xyz" has no drive
    # and is not absolute on Windows, where the clone plan would not check it.
    service.set_constant(
        "missing_dir",
        str(Path(tmp_path.anchor) / "definitely" / "not" / "here" / "xyz"),
    )
    service.add_module("Anat", "Anatomy")
    service.update_module("Anat", rater="rater1")
    # Module filters are written by the configuration flow; set one directly.
    for module in service._settings["qcmodule"].values():
        if module["name"] == "Anat":
            module["qc_filter"] = FILTER
    service.add_module("Rest", "Resting")
    service.update_module("Rest", rater="rater2")
    service.save()
    frame = pd.DataFrame(
        {
            "easyqcid": ["S01_01", "S02_01"],
            "site": ["A", "B"],
            "scan": ["02", "007"],
        }
    )
    TableService().save_table(project, "easyqc_all", frame)
    TableService().save_table(project, "easyqc_extra", frame.iloc[:1])
    rating = project.rating_dir / "Anat" / "rater1"
    rating.mkdir(parents=True)
    (rating / "Anat-rater1-S01_01.json").write_text("{}", encoding="utf-8")
    return service, project


def _module_ids(service, *names):
    summary = ProjectCloneService(service).inspect("SRC")
    by_name = {module.name: module.module_id for module in summary.modules}
    return tuple(by_name[name] for name in names)


def _options(service, tmp_path, **overrides):
    summary = ProjectCloneService(service).inspect("SRC")
    values = dict(
        new_name="COPY",
        location=tmp_path / "data",
        constants=dict(summary.constants),
        module_ids=tuple(module.module_id for module in summary.modules),
    )
    values.update(overrides)
    return ProjectCloneOptions(**values)


def test_inspect_summarizes_constants_modules_tables_and_ratings(source):
    service, project = source
    summary = ProjectCloneService(service).inspect("SRC")

    assert summary.project_path == project.path
    assert set(summary.constants) == {"subjects_dir", "missing_dir"}
    names = [module.name for module in summary.modules]
    assert "Anat" in names and "Rest" in names
    anat = next(module for module in summary.modules if module.name == "Anat")
    assert anat.filter_columns == ("site",)
    assert anat.rating_files == 1
    assert summary.master_list.columns == ("easyqcid", "site", "scan")
    assert [table.file_name for table in summary.other_tables] == ["easyqc_extra.csv"]


def test_full_clone_copies_selected_content_and_leaves_source_untouched(
    source,
    tmp_path,
):
    service, project = source
    before = _tree_digest(project.path)
    registry_before = json.loads(service.registry_path.read_text(encoding="utf-8"))
    clone = ProjectCloneService(service)
    options = _options(
        service,
        tmp_path,
        constants={"subjects_dir": "/new/data/root"},
        other_tables=("easyqc_extra.csv",),
        copy_ratings=True,
    )

    created = clone.clone("SRC", options)

    assert created.path == tmp_path / "data" / "easyqc_COPY"
    assert _tree_digest(project.path) == before
    assert service.registry.projects["COPY"].path == created.path
    assert service.registry.last_project == registry_before["last_project"]
    assert not list((tmp_path / "data").glob(".easyqc_clone_*"))

    reloaded = ProjectService(service.registry_path)
    reloaded.load("COPY")
    assert reloaded.constants() == {"subjects_dir": "/new/data/root"}
    copied_modules = {module.name: module for module in reloaded.get_modules().values()}
    assert copied_modules["Anat"].rater == "rater1"
    assert copied_modules["Anat"].qc_filter == FILTER
    source_ids = set(_module_ids(service, "Anat", "Rest"))
    new_ids = {path.stem for path in (created.path / "modules").glob("*.json")}
    assert new_ids and not (new_ids & source_ids)

    table = TableService().load_table(created, "easyqc_all")
    assert list(table["scan"]) == ["02", "007"]
    assert (created.path / "Table" / "easyqc_extra.csv").is_file()
    assert (created.path / "RatingFiles" / "Anat" / "rater1" / "Anat-rater1-S01_01.json").is_file()


def test_structure_only_master_list_keeps_columns_and_types(source, tmp_path):
    service, _project = source
    created = ProjectCloneService(service).clone(
        "SRC",
        _options(service, tmp_path, master_list="structure"),
    )
    table = TableService().load_table(created, "easyqc_all")
    assert list(table.columns) == ["easyqcid", "site", "scan"]
    assert len(table) == 0
    assert (created.path / "Table" / "easyqc_all.csv.types.json").is_file()
    assert not (created.path / "RatingFiles" / "Anat").exists()


def test_module_subset_without_raters_filters_or_list(source, tmp_path):
    service, _project = source
    created = ProjectCloneService(service).clone(
        "SRC",
        _options(
            service,
            tmp_path,
            module_ids=_module_ids(service, "Anat"),
            keep_raters=False,
            keep_module_filters=False,
            master_list="none",
            copy_other_settings=False,
        ),
    )
    reloaded = ProjectService(service.registry_path)
    reloaded.load("COPY")
    modules = list(reloaded.get_modules().values())
    assert [module.name for module in modules] == ["Anat"]
    assert modules[0].rater is None
    assert modules[0].qc_filter is None
    assert not (created.path / "Table" / "easyqc_all.csv").exists()
    settings = json.loads(created.settings_path.read_text(encoding="utf-8"))
    assert settings["variables"] == {}
    assert settings["select_filter"] is None


def test_plan_reports_errors_and_warnings_without_writing(source, tmp_path):
    service, project = source
    clone = ProjectCloneService(service)
    occupied = tmp_path / "data" / "easyqc_BUSY"
    occupied.mkdir()
    (occupied / "keep.txt").write_text("x", encoding="utf-8")

    def codes(issues):
        return [issue.code for issue in issues]

    assert "name_invalid" in codes(
        clone.plan("SRC", _options(service, tmp_path, new_name="bad name")).errors
    )
    assert "name_exists" in codes(
        clone.plan("SRC", _options(service, tmp_path, new_name="SRC")).errors
    )
    assert "target_not_empty" in codes(
        clone.plan("SRC", _options(service, tmp_path, new_name="BUSY")).errors
    )
    assert "location_missing" in codes(
        clone.plan("SRC", _options(service, tmp_path, location=tmp_path / "nope")).errors
    )

    plan = clone.plan("SRC", _options(service, tmp_path, master_list="none"))
    assert plan.can_clone
    warning_codes = codes(plan.warnings)
    assert "filter_columns_missing" in warning_codes
    assert "constant_path_missing" in warning_codes
    assert not (tmp_path / "data" / "easyqc_COPY").exists()

    with pytest.raises(ProjectCloneError) as error:
        clone.clone("SRC", _options(service, tmp_path, new_name="BUSY"))
    assert error.value.issues[0].code == "target_not_empty"
    assert (occupied / "keep.txt").read_text(encoding="utf-8") == "x"


def test_failed_assembly_leaves_no_project_and_no_registration(
    source,
    tmp_path,
    monkeypatch,
):
    service, _project = source
    clone = ProjectCloneService(service)

    def broken_save(*_args, **_kwargs):
        raise OSError("disk full")

    monkeypatch.setattr("core.project_clone_service.FileUtils.safe_json_save", broken_save)
    with pytest.raises(OSError):
        clone.clone("SRC", _options(service, tmp_path))

    assert "COPY" not in service.registry.projects
    assert not (tmp_path / "data" / "easyqc_COPY").exists()
    assert not list((tmp_path / "data").glob(".easyqc_clone_*"))


def test_failed_registration_removes_published_clone(source, tmp_path, monkeypatch):
    service, _project = source
    clone = ProjectCloneService(service)
    registry_before = service.registry_path.read_bytes()

    def broken_registry():
        raise OSError("registry is read-only")

    monkeypatch.setattr(service, "_save_registry", broken_registry)
    with pytest.raises(OSError):
        clone.clone("SRC", _options(service, tmp_path))

    assert "COPY" not in service.registry.projects
    assert service.registry_path.read_bytes() == registry_before
    assert not (tmp_path / "data" / "easyqc_COPY").exists()


def test_clone_into_existing_empty_directory(source, tmp_path):
    service, _project = source
    (tmp_path / "data" / "easyqc_COPY").mkdir()
    created = ProjectCloneService(service).clone("SRC", _options(service, tmp_path))
    assert created.settings_path.is_file()


# --- Rating census: one pass over the rating tree ----------------------------


def _write(path: Path, size: int) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"x" * size)


def _crowd_ratings(project, tmp_path) -> Path:
    """Grow the fixture's rating tree so every census rule is exercised.

    Returns the rating root.  Besides the fixture's ``Anat/rater1/*.json`` there
    are nested and non-JSON files, an upper-case extension, links to files and
    directories, two directories whose names casefold alike (``REST``/``rest``)
    and files that belong to no module.
    """
    rating = project.rating_dir
    _write(rating / "Anat" / "rater1" / "sub" / "deep.json", 13)
    (rating / "Anat" / "rater1" / "alias.json").symlink_to("Anat-rater1-S01_01.json")
    _write(rating / "Anat" / "notes.txt", 20)
    _write(rating / "Anat" / ".DS_Store", 10)
    _write(rating / "Anat" / "UP.JSON", 22)
    _write(tmp_path / "targets" / "file.txt", 30)
    (rating / "Anat" / "link_file").symlink_to(
        os.path.relpath(tmp_path / "targets" / "file.txt", rating / "Anat")
    )
    (rating / "Anat" / "link_broken").symlink_to("nowhere")
    (rating / "Anat" / "link_dir").symlink_to("rater1")
    _write(rating / "REST" / "Rest-rater2-S01_01.json", 41)
    _write(rating / "rest" / "a.log", 52)
    _write(rating / "rest" / "b.log", 53)
    _write(rating / "loose.json", 62)
    _write(rating / "Other" / "notes.txt", 63)
    _write(rating / "Other" / "deep" / "x.json", 64)
    (rating / "AnatLink").symlink_to("Anat")
    (rating / "DeadLink").symlink_to("nowhere")
    return rating


class _SpiedEntry:
    """``os.DirEntry`` stand-in that reports the calls which may stat the entry."""

    def __init__(self, entry, spy: "_FsSpy") -> None:
        self._entry = entry
        self._spy = spy

    @property
    def name(self):
        return self._entry.name

    @property
    def path(self):
        return self._entry.path

    def stat(self, *, follow_symlinks: bool = True):
        self._spy._stat(self._entry.path)
        return self._entry.stat(follow_symlinks=follow_symlinks)

    def is_dir(self, *, follow_symlinks: bool = True) -> bool:
        self._spy._stat(self._entry.path)
        return self._entry.is_dir(follow_symlinks=follow_symlinks)

    def is_file(self, *, follow_symlinks: bool = True) -> bool:
        self._spy._stat(self._entry.path)
        return self._entry.is_file(follow_symlinks=follow_symlinks)

    def is_symlink(self) -> bool:
        return self._entry.is_symlink()


class _SpiedScandir:
    def __init__(self, iterator, spy: "_FsSpy") -> None:
        self._iterator = iterator
        self._spy = spy

    def __enter__(self):
        return self

    def __exit__(self, *_exc) -> None:
        self.close()

    def __iter__(self):
        for entry in self._iterator:
            yield _SpiedEntry(entry, self._spy)

    def close(self) -> None:
        self._iterator.close()


class _FsSpy:
    """Count directory listings and file stats while installed by monkeypatch.

    A listing is counted for its directory whichever API lists it: ``os.scandir``,
    ``os.listdir``, ``Path.iterdir``, ``Path.glob`` or ``Path.rglob`` (a recursive
    glob lists every directory below its start).  A stat is counted for
    ``os.stat``, ``os.lstat``, ``Path.stat`` and for ``stat``/``is_dir``/``is_file``
    on the entries ``os.scandir`` hands out.  Paths are normalized keys.
    """

    def __init__(self) -> None:
        self.listings: Counter[str] = Counter()
        self.stats: Counter[str] = Counter()
        self._scandir = os.scandir

    @staticmethod
    def _key(path) -> str:
        return os.path.normcase(os.path.normpath(os.fspath(path)))

    def _list(self, directory) -> None:
        self.listings[self._key(directory)] += 1

    def _stat(self, path) -> None:
        if not isinstance(path, int):  # descriptors are never census targets
            self.stats[self._key(path)] += 1

    def _list_tree(self, directory) -> None:
        pending = [os.fspath(directory)]
        while pending:
            current = pending.pop()
            self._list(current)
            try:
                with self._scandir(current) as entries:
                    for entry in entries:
                        if entry.is_dir(follow_symlinks=False):
                            pending.append(entry.path)
            except PermissionError:
                continue

    def start(self, monkeypatch) -> None:
        scandir, listdir, os_stat, os_lstat = os.scandir, os.listdir, os.stat, os.lstat
        path_stat, path_iterdir, path_glob, path_rglob = (
            Path.stat,
            Path.iterdir,
            Path.glob,
            Path.rglob,
        )
        self._scandir = scandir

        def spied_scandir(path="."):
            self._list(path)
            return _SpiedScandir(scandir(path), self)

        def spied_listdir(path="."):
            self._list(path)
            return listdir(path)

        def spied_stat(path, *args, **kwargs):
            self._stat(path)
            return os_stat(path, *args, **kwargs)

        def spied_lstat(path, *args, **kwargs):
            self._stat(path)
            return os_lstat(path, *args, **kwargs)

        def spied_path_stat(self_path, *args, **kwargs):
            self._stat(self_path)
            return path_stat(self_path, *args, **kwargs)

        def spied_iterdir(self_path):
            self._list(self_path)
            return path_iterdir(self_path)

        def spied_glob(self_path, pattern):
            self._list(self_path)
            return path_glob(self_path, pattern)

        def spied_rglob(self_path, pattern):
            self._list_tree(self_path)
            return path_rglob(self_path, pattern)

        monkeypatch.setattr(os, "scandir", spied_scandir)
        monkeypatch.setattr(os, "listdir", spied_listdir)
        monkeypatch.setattr(os, "stat", spied_stat)
        monkeypatch.setattr(os, "lstat", spied_lstat)
        monkeypatch.setattr(Path, "stat", spied_path_stat)
        monkeypatch.setattr(Path, "iterdir", spied_iterdir)
        monkeypatch.setattr(Path, "glob", spied_glob)
        monkeypatch.setattr(Path, "rglob", spied_rglob)

    def _below(self, root: Path, counter: Counter[str]) -> Counter[str]:
        top = self._key(root)
        return Counter(
            {
                key: count
                for key, count in counter.items()
                if key == top or key.startswith(top + os.sep)
            }
        )

    def listings_below(self, root: Path) -> Counter[str]:
        """Listings of ``root`` and of every directory below it."""
        return self._below(root, self.listings)

    def stats_below(self, root: Path) -> Counter[str]:
        """Stats of ``root`` and of everything below it."""
        return self._below(root, self.stats)


def _rating_tree_paths(root: Path) -> tuple[list[str], list[str]]:
    """Keys of the real directories and of the regular files below ``root``.

    Reads the tree with ``os.scandir`` directly and does not follow directory
    links, so it can run before the spy is installed.
    """
    directories: list[str] = []
    files: list[str] = []
    pending = [root]
    while pending:
        current = pending.pop()
        directories.append(_FsSpy._key(current))
        with os.scandir(current) as entries:
            for entry in entries:
                if entry.is_dir(follow_symlinks=False):
                    pending.append(Path(entry.path))
                elif entry.is_file() and not entry.is_symlink():
                    files.append(_FsSpy._key(entry.path))
    return sorted(directories), sorted(files)


def test_inspect_rating_numbers_with_siblings_loose_files_and_symlinks(source, tmp_path):
    """The numbers are those the two-to-three-pass census reported.

    They were recorded by running this layout on the code before the single
    pass replaced it.
    """
    service, project = source
    _crowd_ratings(project, tmp_path)
    # REST and rest are two directories only on a case-sensitive filesystem.
    casefold_rest = [
        name for name in os.listdir(project.rating_dir) if name.casefold() == "rest"
    ]
    if len(casefold_rest) != 2:
        pytest.skip("filesystem is case-insensitive")

    summary = ProjectCloneService(service).inspect("SRC")

    by_name = {module.name: module for module in summary.modules}
    anat = by_name["Anat"]
    # UP.JSON is a file of the directory but not a "rating file": on POSIX
    # Path.rglob("*.json") tells case apart.
    assert (anat.rating_files, anat.rating_dir_files, anat.rating_bytes) == (3, 7, 99)
    # Of two directories whose names casefold alike the later one in directory
    # order owns the module, exactly as the directory lookup did.
    later = [name for name in os.listdir(project.rating_dir) if name.casefold() == "rest"][-1]
    rest = by_name["Rest"]
    assert (rest.rating_files, rest.rating_bytes) == {
        "REST": (1, 41),
        "rest": (0, 105),
    }[later]
    # Everything below the root counts, whichever directory holds it (the
    # 1-byte writer lock save_table leaves in the root excepted).
    assert summary.rating_bytes == 434


def test_plan_file_count_covers_every_rating_file_but_rating_files_counts_json_only(
    source,
    tmp_path,
):
    service, project = source
    _write(project.rating_dir / "Anat" / "rater1" / ".DS_Store", 10)
    _write(project.rating_dir / "Anat" / "rater1" / "backup.txt", 20)

    clone = ProjectCloneService(service)
    anat = next(module for module in clone.inspect("SRC").modules if module.name == "Anat")
    # plan() used to recount the module directory itself: every regular file,
    # not only the JSON ones.
    module_ids = _module_ids(service, "Anat")
    without = clone.plan("SRC", _options(service, tmp_path, module_ids=module_ids))
    with_ratings = clone.plan(
        "SRC", _options(service, tmp_path, module_ids=module_ids, copy_ratings=True)
    )
    assert with_ratings.file_count == without.file_count + 3
    assert with_ratings.total_bytes == without.total_bytes + 32

    assert anat.rating_files == 1
    assert anat.rating_dir_files == 3
    assert anat.rating_bytes == 32


def test_inspect_lists_each_rating_directory_once_and_stats_each_file_once(
    source,
    tmp_path,
    monkeypatch,
):
    service, project = source
    rating = _crowd_ratings(project, tmp_path)
    directories, files = _rating_tree_paths(rating)
    spy = _FsSpy()
    spy.start(monkeypatch)

    ProjectCloneService(service).inspect("SRC")

    assert spy.listings_below(rating) == Counter(directories)
    assert {path: spy.stats[path] for path in files if spy.stats[path] > 1} == {}


def test_plan_with_summary_does_not_rescan_ratings(source, tmp_path, monkeypatch):
    service, project = source
    rating = _crowd_ratings(project, tmp_path)
    clone = ProjectCloneService(service)
    summary = clone.inspect("SRC")
    options = _options(service, tmp_path, copy_ratings=True)
    # What clone() computes: a fresh inspection, no summary.
    fresh = clone.plan("SRC", options)
    spy = _FsSpy()
    spy.start(monkeypatch)

    plans = [clone.plan("SRC", options, summary=summary) for _ in range(5)]

    assert [(plan.file_count, plan.total_bytes) for plan in plans] == [
        (fresh.file_count, fresh.total_bytes)
    ] * 5
    assert spy.listings_below(rating) == {}
    assert spy.stats_below(rating) == {}


def test_inspect_applies_the_glob_case_rules_of_the_platform(source, monkeypatch):
    """Path.rglob("*.json") ignores case on Windows and nowhere else."""
    service, project = source
    _write(project.rating_dir / "Anat" / "rater1" / "UP.JSON", 22)
    clone = ProjectCloneService(service)
    installed = clone_service._JSON_NAME  # what the module picked for this platform

    def anat_counts():
        anat = next(module for module in clone.inspect("SRC").modules if module.name == "Anat")
        return anat.rating_files, anat.rating_dir_files, anat.rating_bytes

    # Windows: pathlib compiles the glob with re.IGNORECASE.
    windows = clone_service._glob_name_matcher("*.json", ignore_case=True)
    monkeypatch.setattr(clone_service, "_JSON_NAME", windows)
    assert anat_counts() == (2, 2, 24)
    # POSIX: names are matched as they are.
    posix = clone_service._glob_name_matcher("*.json", ignore_case=False)
    monkeypatch.setattr(clone_service, "_JSON_NAME", posix)
    assert anat_counts() == (1, 2, 24)
    # Installed by default: the matcher of the flavour Path uses on this platform.
    assert bool(installed("UP.JSON")) is (os.name == "nt")


def test_inspect_handles_a_project_without_rating_directory(source):
    service, project = source
    shutil.rmtree(project.rating_dir)

    summary = ProjectCloneService(service).inspect("SRC")

    assert summary.rating_bytes == 0
    assert all(module.rating_files == 0 for module in summary.modules)
    assert all(module.rating_dir_files == 0 for module in summary.modules)
    assert all(module.rating_bytes == 0 for module in summary.modules)


# --- Lock files and unreadable directories in the rating tree -----------------

# chmod 000 does not make a directory unreadable for root, and does not deny
# listing it on Windows.
_UNREADABLE_DIR = pytest.mark.skipif(
    os.name == "nt" or os.geteuid() == 0,
    reason="chmod 000 does not make a directory unreadable here",
)


@contextmanager
def _unreadable(directory: Path):
    """Make ``directory`` unreadable; restore it so the tree can be removed."""

    directory.chmod(0)
    try:
        yield directory
    finally:
        directory.chmod(0o700)


def test_inspect_leaves_the_lock_files_in_the_rating_root_out_of_the_size(source):
    service, project = source
    rating = project.rating_dir
    # What every rating save leaves in the root ...
    with rating_write_lock(rating / "Anat" / "rater1" / "Anat-rater1-S01_01.json"):
        pass
    # ... and the name the journal hands to that same lock.
    _write(rating / ".journal-transaction.json", 1)
    locks = [rating / ".easyqc-rating-write.lock", rating / ".journal-transaction.json"]
    lock_bytes = sum(path.stat().st_size for path in locks)
    everything = sum(path.stat().st_size for path in rating.rglob("*") if path.is_file())

    summary = ProjectCloneService(service).inspect("SRC")

    assert lock_bytes == 2
    assert summary.rating_bytes == everything - lock_bytes


def test_inspect_counts_a_modules_rating_files_the_same_with_lock_files_beside_them(
    source,
):
    service, project = source
    _write(project.rating_dir / ".journal-transaction.json", 1)
    _write(project.rating_dir / "Anat" / "rater1" / "Anat-rater1-S02_01.json", 30)

    summary = ProjectCloneService(service).inspect("SRC")

    anat = next(module for module in summary.modules if module.name == "Anat")
    # What the census reported before the lock files were left out.
    assert (anat.rating_files, anat.rating_dir_files, anat.rating_bytes) == (2, 2, 32)
    assert summary.rating_bytes == 32


def test_inspect_counts_a_lock_named_file_inside_a_module_rating_directory(source):
    """Only the root is guarded: below it such a file is rating data."""
    service, project = source
    _write(project.rating_dir / "Anat" / "rater1" / ".easyqc-rating-write.lock", 5)

    summary = ProjectCloneService(service).inspect("SRC")

    anat = next(module for module in summary.modules if module.name == "Anat")
    assert (anat.rating_files, anat.rating_dir_files, anat.rating_bytes) == (1, 2, 7)
    assert summary.rating_bytes == 7


@_UNREADABLE_DIR
@pytest.mark.parametrize(
    ("relative", "anat_counts"),
    [("Anat/rater2", (1, 1, 2)), ("Anat", (0, 0, 0))],
)
def test_inspect_reports_a_rating_directory_it_could_not_read(
    source,
    relative,
    anat_counts,
):
    """A directory below a module's, and the module's own."""
    service, project = source
    locked = project.rating_dir / relative
    _write(locked / "Anat-rater2-S01_01.json", 40)

    with _unreadable(locked):
        summary = ProjectCloneService(service).inspect("SRC")

    assert summary.unreadable_rating_dirs == (locked,)
    anat = next(module for module in summary.modules if module.name == "Anat")
    assert (anat.rating_files, anat.rating_dir_files, anat.rating_bytes) == anat_counts


@_UNREADABLE_DIR
def test_inspect_reports_every_rating_directory_it_could_not_read(source):
    service, project = source
    rating = project.rating_dir
    first, second = rating / "Anat" / "rater2", rating / "Other" / "locked"
    _write(first / "a.json", 40)
    _write(second / "b.json", 50)

    with _unreadable(first), _unreadable(second):
        summary = ProjectCloneService(service).inspect("SRC")

    assert summary.unreadable_rating_dirs == (first, second)


@_UNREADABLE_DIR
def test_unreadable_rating_directory_stops_the_clone_before_anything_is_written(
    source,
    tmp_path,
):
    service, project = source
    locked = project.rating_dir / "Anat" / "rater2"
    _write(locked / "Anat-rater2-S01_01.json", 40)
    before = _tree_digest(project.path)
    clone = ProjectCloneService(service)
    options = _options(service, tmp_path, copy_ratings=True)

    with _unreadable(locked):
        plan = clone.plan("SRC", options)
        with pytest.raises(ProjectCloneError) as error:
            clone.clone("SRC", options)

    assert [issue.code for issue in plan.errors] == ["rating_dir_unreadable"]
    assert plan.errors[0].params == {"path": str(locked)}
    assert error.value.issues == plan.errors
    assert not (tmp_path / "data" / "easyqc_COPY").exists()
    assert not list((tmp_path / "data").glob(".easyqc_clone_*"))
    assert "COPY" not in service.registry.projects
    assert _tree_digest(project.path) == before


@_UNREADABLE_DIR
def test_unreadable_rating_directory_only_warns_when_ratings_are_not_copied(
    source,
    tmp_path,
):
    service, project = source
    locked = project.rating_dir / "Anat" / "rater2"
    _write(locked / "Anat-rater2-S01_01.json", 40)
    clone = ProjectCloneService(service)
    options = _options(service, tmp_path)

    with _unreadable(locked):
        plan = clone.plan("SRC", options)
        created = clone.clone("SRC", options)

    assert plan.errors == ()
    undercounted = [
        issue for issue in plan.warnings if issue.code == "rating_preview_undercounted"
    ]
    assert [issue.params for issue in undercounted] == [{"path": str(locked)}]
    # Every module and the master list, no ratings.
    reloaded = ProjectService(service.registry_path)
    reloaded.load("COPY")
    names = {module.name for module in clone.inspect("SRC").modules}
    assert {module.name for module in reloaded.get_modules().values()} == names
    assert (created.path / "Table" / "easyqc_all.csv").is_file()
    assert not (created.path / "RatingFiles" / "Anat").exists()


@_UNREADABLE_DIR
def test_unreadable_rating_root_still_fails_loudly(source):
    service, project = source

    with _unreadable(project.rating_dir):
        with pytest.raises(PermissionError):
            ProjectCloneService(service).inspect("SRC")


def test_clone_copies_a_symlinked_rating_file_by_content(source, tmp_path):
    """Pins the current behaviour: a link becomes a plain file, same content."""
    service, project = source
    target = project.rating_dir / "Anat" / "rater1" / "Anat-rater1-S01_01.json"
    target.write_text('{"rating": 2}', encoding="utf-8")
    (target.parent / "alias.json").symlink_to(target.name)

    created = ProjectCloneService(service).clone(
        "SRC", _options(service, tmp_path, copy_ratings=True)
    )

    copied = created.rating_dir / "Anat" / "rater1" / "alias.json"
    assert not copied.is_symlink()
    assert copied.read_text(encoding="utf-8") == '{"rating": 2}'
