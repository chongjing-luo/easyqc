import errno
import json
import os
import stat
import threading

import pytest

from utils import file_utils as file_utils_module
from utils.file_utils import FileUtils, UnparsableFileError, unparsable_reason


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


# R-9: callers show this text as it is. "Expecting value: line 1 column 1"
# alone did not say which settings, rating, module or project list file is
# broken; the path now comes before the parser's own reason.

@pytest.mark.parametrize(
    "content",
    [
        pytest.param(b"", id="empty"),
        pytest.param(b'{"schema_version": 3, "qcmodu', id="truncated"),
        pytest.param("不是 JSON".encode("utf-8"), id="not-json"),
        pytest.param(b'\xef\xbb\xbf{"a": 1}', id="utf-8-bom"),
    ],
)
def test_safe_json_load_names_the_file_when_the_json_is_broken(tmp_path, content) -> None:
    path = tmp_path / "settings_A1.json"
    path.write_bytes(content)

    with pytest.raises(ValueError) as excinfo:
        FileUtils.safe_json_load(path)

    # What the callers catch (``except ValueError``, ``except
    # json.JSONDecodeError``) still catches it.
    assert isinstance(excinfo.value, json.JSONDecodeError)
    # What the parser says about the content is kept, after the file's path.
    with pytest.raises(json.JSONDecodeError) as reference:
        json.loads(content.decode("utf-8"))
    assert str(excinfo.value) == f"无法解析 {path}：{reference.value}"
    assert str(excinfo.value).count(str(path)) == 1


def test_safe_json_load_names_the_file_when_it_is_not_utf8(tmp_path) -> None:
    path = tmp_path / "settings_A1.json"
    content = '{"name": "张三"}'.encode("gbk")
    path.write_bytes(content)

    with pytest.raises(ValueError) as excinfo:
        FileUtils.safe_json_load(path)

    # What the codec says about the bytes is kept, after the file's path.
    with pytest.raises(UnicodeDecodeError) as reference:
        content.decode("utf-8")
    assert str(excinfo.value) == f"无法解析 {path}：{reference.value}"
    assert str(excinfo.value).count(str(path)) == 1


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


# L-4: os.replace only changes an entry in the parent directory, and that
# change lives in memory until the directory itself is fsynced. The file was
# always fsynced; without the second fsync a crash could lose the new file.


def _record_fsync_targets(monkeypatch, directory_error=None):
    """Stand-in for os.fsync: record what each descriptor is (kind, inode);
    with directory_error, the directory call raises it instead."""
    real_fsync = os.fsync
    targets = []

    def recording_fsync(descriptor):
        info = os.fstat(descriptor)
        kind = "directory" if stat.S_ISDIR(info.st_mode) else "file"
        targets.append((kind, info.st_ino))
        if kind == "directory" and directory_error is not None:
            raise directory_error
        real_fsync(descriptor)

    monkeypatch.setattr(os, "fsync", recording_fsync)
    return targets


@pytest.mark.skipif(os.name != "posix", reason="directory fsync is POSIX only")
def test_atomic_write_fsyncs_the_parent_directory_after_replace(monkeypatch, tmp_path) -> None:
    path = tmp_path / "settings.json"
    path.write_text('{"old": true}', encoding="utf-8")
    targets = _record_fsync_targets(monkeypatch)
    real_replace = os.replace

    def recording_replace(source, target):
        targets.append(("replace", None))
        real_replace(source, target)

    monkeypatch.setattr(os, "replace", recording_replace)

    FileUtils.safe_json_save(path, {"new": True})

    assert targets == [
        ("file", path.stat().st_ino),
        ("replace", None),
        ("directory", tmp_path.stat().st_ino),
    ]
    assert json.loads(path.read_text(encoding="utf-8")) == {"new": True}


def test_fsync_directory_is_skipped_on_windows(monkeypatch, tmp_path) -> None:
    targets = _record_fsync_targets(monkeypatch)

    # pathlib picks its Path class from os.name, so the stand-in is limited to
    # the call under test and is gone again before anything is asserted.
    with monkeypatch.context() as patched:
        patched.setattr(os, "name", "nt")
        file_utils_module._fsync_directory(tmp_path)

    assert targets == []


@pytest.mark.skipif(os.name != "posix", reason="directory fsync is POSIX only")
@pytest.mark.parametrize("unsupported_errno", ["EBADF", "EINVAL", "ENOTSUP", "EOPNOTSUPP"])
def test_atomic_write_ignores_unsupported_directory_fsync(monkeypatch, tmp_path, unsupported_errno) -> None:
    path = tmp_path / "settings.json"
    path.write_text('{"old": true}', encoding="utf-8")
    # Both spellings share one value on Linux (95); they are listed separately
    # so the case keeps its meaning on a platform that tells them apart.
    targets = _record_fsync_targets(
        monkeypatch,
        directory_error=OSError(getattr(errno, unsupported_errno), "directory fsync unsupported"),
    )

    FileUtils.safe_json_save(path, {"new": True})

    assert [kind for kind, _ in targets] == ["file", "directory"]
    assert json.loads(path.read_text(encoding="utf-8")) == {"new": True}
    assert [p.name for p in tmp_path.iterdir()] == ["settings.json"]


@pytest.mark.skipif(os.name != "posix", reason="directory fsync is POSIX only")
def test_atomic_write_raises_after_replace_when_directory_fsync_fails(monkeypatch, tmp_path) -> None:
    path = tmp_path / "settings.json"
    path.write_text('{"old": true}', encoding="utf-8")
    _record_fsync_targets(monkeypatch, directory_error=OSError(errno.EIO, "fsync failed"))
    real_open = os.open
    opened_directories = []

    def recording_open(target, flags, *args, **kwargs):
        descriptor = real_open(target, flags, *args, **kwargs)
        if str(target) == str(tmp_path):
            opened_directories.append(descriptor)
        return descriptor

    monkeypatch.setattr(os, "open", recording_open)

    with pytest.raises(OSError) as excinfo:
        FileUtils.safe_json_save(path, {"new": True})

    assert excinfo.value.errno == errno.EIO
    # The rename had already happened: the target holds the complete new
    # content and no temporary file is left behind.
    assert json.loads(path.read_text(encoding="utf-8")) == {"new": True}
    assert [p.name for p in tmp_path.iterdir()] == ["settings.json"]
    # The directory descriptor is closed on this failure path too.
    assert len(opened_directories) == 1
    with pytest.raises(OSError):
        os.fstat(opened_directories[0])


def test_unparsable_file_errors_keep_the_path_and_the_reason_apart(tmp_path) -> None:
    """R-9：调用方自己点名文件时用 reason，路径不会在一句话里出现两遍。"""
    path = tmp_path / "settings_A1.json"
    path.write_bytes(b'{"a": ')

    with pytest.raises(ValueError) as excinfo:
        FileUtils.safe_json_load(path)

    error = excinfo.value
    assert isinstance(error, UnparsableFileError)
    assert isinstance(error, json.JSONDecodeError)
    assert error.path == str(path)
    assert error.reason.startswith("Expecting ")
    assert unparsable_reason(error) == error.reason
    assert str(error) == f"无法解析 {path}：{error.reason}"

    path.write_bytes("张".encode("gbk"))
    with pytest.raises(ValueError) as excinfo:
        FileUtils.safe_json_load(path)
    assert isinstance(excinfo.value, UnparsableFileError)
    assert unparsable_reason(excinfo.value).startswith("'utf-8' codec can't decode")
    assert unparsable_reason(ValueError("其它错误")) == "其它错误"
