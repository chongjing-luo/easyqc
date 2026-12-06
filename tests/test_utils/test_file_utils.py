import json
import os
import stat
import threading

import pytest

from utils import file_utils as file_utils_module
from utils.file_utils import FileUtils


def test_read_file_returns_content_and_none_for_missing_file(tmp_path) -> None:
    path = tmp_path / "hello.txt"
    path.write_text("hello", encoding="utf-8")

    file_utils = FileUtils()

    assert file_utils.read_file(str(path)) == "hello"
    assert file_utils.read_file(str(tmp_path / "missing.txt")) is None


def test_copy_file_copies_named_files_and_subdirs(tmp_path) -> None:
    source = tmp_path / "source"
    target = tmp_path / "target"
    (source / "sub").mkdir(parents=True)
    (source / "sub" / "a.txt").write_text("A", encoding="utf-8")

    copied = FileUtils().copy_file(str(source), str(target), "a.txt", subdir_list=["sub"])

    assert copied == [str(target / "sub" / "a.txt")]
    assert (target / "sub" / "a.txt").read_text(encoding="utf-8") == "A"


def test_safe_json_save_uses_atomic_replace(tmp_path) -> None:
    path = tmp_path / "rating.json"
    path.write_text('{"old": true}', encoding="utf-8")

    FileUtils.safe_json_save(path, {"new": True})

    assert json.loads(path.read_text(encoding="utf-8")) == {"new": True}
    assert not list(tmp_path.glob("*.tmp.*"))


def test_atomic_write_keeps_original_when_replace_fails(monkeypatch, tmp_path) -> None:
    path = tmp_path / "rating.json"
    path.write_text('{"old": true}', encoding="utf-8")

    def fail_replace(*args, **kwargs):
        raise OSError("replace failed")

    monkeypatch.setattr("utils.file_utils.os.replace", fail_replace)

    try:
        FileUtils.safe_json_save(path, {"new": True})
    except OSError:
        pass

    assert json.loads(path.read_text(encoding="utf-8")) == {"old": True}
    assert not list(tmp_path.glob(".*.tmp.*"))


def test_safe_json_load_reads_json(tmp_path) -> None:
    path = tmp_path / "rating.json"
    path.write_text('{"ok": true}', encoding="utf-8")

    assert FileUtils.safe_json_load(path) == {"ok": True}


# AC-6 regression: atomic persistence must never leave a truncated/half-written
# file. BUG-3 was already fixed before this test landed (atomic_write shipped in
# phase 0), but the contract is load-bearing for settings/registry/rating/CSV
# writes, so it gets an explicit gate.


def test_atomic_write_produces_complete_new_content_and_no_partial_file(tmp_path) -> None:
    """On success the target is byte-for-byte the new content and no temp
    fragment remains in the directory."""
    path = tmp_path / "settings.json"
    path.write_text('{"old": true}', encoding="utf-8")
    new_content = '{"schema_version": 1, "qcmodule": {}}'

    FileUtils.atomic_write(path, new_content)

    assert path.read_text(encoding="utf-8") == new_content
    # no temp fragments
    assert [p.name for p in tmp_path.iterdir()] == ["settings.json"]


def test_atomic_write_preserves_caller_newline_bytes(tmp_path) -> None:
    path = tmp_path / "canonical.json"
    content = '{"line_feed":"a\\nb","literal_crlf":"a\\r\\nb"}\n'

    FileUtils.atomic_write(path, content)

    assert path.read_bytes() == content.encode("utf-8")


def test_atomic_write_never_leaves_truncated_file_on_failure(tmp_path) -> None:
    """AC-6: if os.replace fails (simulating crash/power-loss at the rename
    step), the target file must be either the pre-save content or absent —
    never a truncated half-write. The temp file must also be cleaned up."""
    path = tmp_path / "projects.json"
    original = '{"projects": {"X": "/x"}, "last_project": "X"}'
    path.write_text(original, encoding="utf-8")

    import utils.file_utils as fu

    def boom(*args, **kwargs):
        raise OSError("disk full during replace")

    # simulate failure at the final rename step
    monkeypatch_target = fu.os
    original_replace = monkeypatch_target.replace
    monkeypatch_target.replace = boom  # type: ignore[method-assign]

    raised = False
    try:
        FileUtils.atomic_write(path, '{"projects": {}, "last_project": null}')
    except OSError:
        raised = True
    finally:
        monkeypatch_target.replace = original_replace  # type: ignore[method-assign]

    assert raised, "atomic_write should propagate the OSError"
    # target is intact (old content), NOT truncated
    assert path.read_text(encoding="utf-8") == original
    # no leftover temp fragment
    assert [p.name for p in tmp_path.iterdir()] == ["projects.json"]


def test_atomic_write_to_missing_parent_creates_dirs(tmp_path) -> None:
    """atomic_write must mkdir parents (ratings live in nested
    RatingFiles/<module>/<rater>/ that may not exist yet)."""
    path = tmp_path / "RatingFiles" / "Anat" / "r1" / "rating.json"
    FileUtils.atomic_write(path, '{"ok": true}')

    assert json.loads(path.read_text(encoding="utf-8")) == {"ok": True}


def test_atomic_write_uses_unique_short_same_directory_temps(
    monkeypatch,
    tmp_path,
) -> None:
    """Two writes in one process must not reuse the same PID-based temp file."""
    path = tmp_path / ("very-long-rating-filename-" + ("x" * 80) + ".json")
    real_replace = __import__("os").replace
    replace_barrier = threading.Barrier(2)
    temp_paths = []
    errors = []

    def synchronized_replace(source, target):
        temp_paths.append(source)
        replace_barrier.wait(timeout=5)
        real_replace(source, target)

    monkeypatch.setattr("utils.file_utils.os.replace", synchronized_replace)

    def write(content: str) -> None:
        try:
            FileUtils.atomic_write(path, content)
        except Exception as exc:  # asserted below with useful failure evidence
            errors.append(exc)

    threads = [
        threading.Thread(target=write, args=('{"writer": 1}',)),
        threading.Thread(target=write, args=('{"writer": 2}',)),
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=10)

    assert not any(thread.is_alive() for thread in threads)
    assert errors == []
    assert len(set(temp_paths)) == 2
    assert all(temp.parent == tmp_path for temp in temp_paths)
    assert all(temp.name.startswith(".eqc-") for temp in temp_paths)
    assert all(len(temp.name) < 32 for temp in temp_paths)
    assert json.loads(path.read_text(encoding="utf-8")) in (
        {"writer": 1},
        {"writer": 2},
    )
    assert [item for item in tmp_path.iterdir() if item != path] == []


@pytest.mark.skipif(os.name != "posix", reason="POSIX permission bits")
def test_atomic_write_keeps_the_permissions_of_the_file_it_replaces(tmp_path) -> None:
    shared = tmp_path / "settings.json"
    shared.write_text("{}", encoding="utf-8")
    os.chmod(shared, 0o664)

    FileUtils.safe_json_save(shared, {"a": 1})

    assert stat.S_IMODE(os.stat(shared).st_mode) == 0o664
    assert json.loads(shared.read_text(encoding="utf-8")) == {"a": 1}


@pytest.mark.skipif(os.name != "posix", reason="POSIX permission bits")
def test_atomic_write_gives_new_files_the_umask_default(monkeypatch, tmp_path) -> None:
    monkeypatch.setattr(file_utils_module, "_PROCESS_UMASK", 0o002)
    created = tmp_path / "new.json"

    FileUtils.atomic_write(created, "{}")

    # Not the private 0o600 of the temporary file.
    assert stat.S_IMODE(os.stat(created).st_mode) == 0o664
