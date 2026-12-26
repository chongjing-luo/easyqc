"""The history in rating files: visits, what saves changed, and that writing it
never loses or damages a rating."""

from __future__ import annotations

import json
import os
import random
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

from core import rating_history
from core.qc_workflow_service import QcReadOnlyError, QcWorkflowService
from core.rating_history import merged_history, rating_changes
from core.rating_service import RatingChangedElsewhereError, RatingService
from models.project import Project
from tests.test_core.test_qc_workflow_service import _FakeExecutor, _module, _subjects
from utils import __version__
from utils.file_utils import FileUtils


ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture(autouse=True)
def clock(monkeypatch):
    """Every look at the clock is one second later: 10:00:01, 10:00:02, …"""

    ticks = iter(range(1, 3000))
    monkeypatch.setattr(
        rating_history,
        "_now",
        lambda: "2026-12-23 10:%02d:%02d" % divmod(next(ticks), 60),
    )


def _window(tmp_path, *, module=None, read_only=False) -> QcWorkflowService:
    """A session as the QC window uses it."""

    session = QcWorkflowService(
        module or _module(),
        _subjects(),
        rating_dir=tmp_path / "RatingFiles" / "AnatQC" / "rater1",
        code_executor=_FakeExecutor(),
    )
    session.record_visits(not read_only)
    return session


def _file(tmp_path, easyqcid="SUB001") -> Path:
    return (
        tmp_path / "RatingFiles" / "AnatQC" / "rater1" / f"AnatQC-rater1-{easyqcid}.json"
    )


def _payload(tmp_path, easyqcid="SUB001") -> dict:
    return json.loads(_file(tmp_path, easyqcid).read_text(encoding="utf-8"))


def _history(tmp_path, easyqcid="SUB001") -> list:
    return _payload(tmp_path, easyqcid)["history"]


def _changes(save) -> list[tuple]:
    return [(x["field"], x["from"], x["to"]) for x in save["changes"]]


# ------------------------------------------------------------ what is recorded
def test_a_visit_has_its_times_and_what_was_saved(tmp_path) -> None:
    window = _window(tmp_path)
    window.set_score("1", "Fair")
    window.set_tag("1", True)
    window.set_notes("moved")
    window.save_and_move(1)

    (visit,) = _history(tmp_path)
    assert list(visit) == ["id", "enter", "leave", "saves"]
    assert (visit["enter"], visit["leave"]) == ("2026-12-23 10:00:01", "2026-12-23 10:00:02")
    (save,) = visit["saves"]
    assert save == {
        "time": _payload(tmp_path)["time"],
        "changes": [
            {"field": "scores.1", "label": "Overall quality", "from": None, "to": "Fair"},
            {"field": "tags.1", "label": "Motion artifact", "from": False, "to": True},
            {"field": "notes", "from": "", "to": "moved"},
        ],
    }
    assert list(_payload(tmp_path))[-1] == "history"  # the rating itself stays on top


def test_a_later_change_keeps_the_earlier_value_and_what_it_was_given_on(tmp_path) -> None:
    window = _window(tmp_path)
    window.launch_viewer()
    window.set_score("1", "Fair")
    window.save_and_move(1)
    first = _payload(tmp_path)

    window.move(-1)
    window.set_notes("only a note")
    window.save()
    window.set_score("1", "Good")
    window.save()
    window.close()

    later = _history(tmp_path)[1]
    note, score = later["saves"]
    assert _changes(note) == [("notes", "", "only a note")]
    assert note["before"] == {"time": first["time"]}
    assert _changes(score) == [("scores.1", "Fair", "Good")]
    assert score["before"]["code_exe"] == first["code_exe"]
    assert score["before"]["viewer_record"] == first["viewer_record"]
    assert score["before"]["easyqc_version"] == __version__
    assert _payload(tmp_path)["scores"]["1"]["value"] == "Good"


def test_only_looking_adds_a_visit_and_nothing_else(tmp_path) -> None:
    window = _window(tmp_path)
    window.set_score("1", "Good")
    window.save_and_move(1)
    before = _payload(tmp_path)
    window.move(-1)
    window.move(1)
    window.close()

    after = _payload(tmp_path)
    assert [set(visit) for visit in after["history"]] == [
        {"id", "enter", "leave", "saves"}, {"id", "enter", "leave"},
    ]
    del before["history"], after["history"]
    assert after == before


def test_items_without_a_rating_get_no_file_but_keep_their_visits(tmp_path) -> None:
    window = _window(tmp_path)
    window.move(1)
    window.move(-1)  # looked at SUB001 before; now it is rated
    assert not _file(tmp_path).parent.exists()
    window.set_score("1", "Good")
    window.save()
    window.close()

    assert [("saves" in visit, "leave" in visit) for visit in _history(tmp_path)] == [
        (False, True), (True, True),
    ]
    assert [path.name for path in _file(tmp_path).parent.iterdir()] == [_file(tmp_path).name]


def test_saving_again_belongs_to_the_same_visit(tmp_path) -> None:
    window = _window(tmp_path)
    window.set_score("1", "Good")
    window.save()
    assert "leave" not in _history(tmp_path)[0]  # still open, or never left
    window.save()  # nothing changed
    window.close()
    (visit,) = _history(tmp_path)
    assert [_changes(save) for save in visit["saves"]] == [[("scores.1", None, "Good")], []]
    assert visit["leave"]


def test_read_only_windows_and_command_sessions_write_nothing(tmp_path) -> None:
    window = _window(tmp_path)
    window.set_score("1", "Good")
    window.save_and_move(1)
    window.close()
    before = _file(tmp_path).read_bytes()

    looking = _window(tmp_path, read_only=True)
    looking.move(1)
    looking.move(-1)
    looking.close()
    command_only = QcWorkflowService(
        _module(), _subjects(), rating_dir=_file(tmp_path).parent, code_executor=_FakeExecutor()
    )
    command_only.close()
    watching = _window(tmp_path, module=_module(watch_mode=True))
    with pytest.raises(QcReadOnlyError):
        watching.save()
    watching.close()
    assert _file(tmp_path).read_bytes() == before

    # Allowing changes starts the visit; read-only again ends it.
    looking = _window(tmp_path, read_only=True)
    looking.record_visits(True)
    looking.record_visits(False)
    assert len(_history(tmp_path)) == 2
    looking.close()
    assert len(_history(tmp_path)) == 2


def test_a_failed_move_after_saving_does_not_end_the_visit(tmp_path) -> None:
    window = _window(tmp_path)
    _file(tmp_path).parent.mkdir(parents=True)
    _file(tmp_path, "SUB002").write_text("{broken", encoding="utf-8")
    window.set_score("1", "Good")
    with pytest.raises(RuntimeError):
        window.save_and_move(1)
    assert window.current_easyqcid == "SUB001"
    left_too_early = _history(tmp_path)[0]["leave"]
    window.close()
    assert _history(tmp_path)[0]["leave"] > left_too_early


def test_the_results_table_and_the_loaded_rating_do_not_change(tmp_path) -> None:
    window = _window(tmp_path)
    window.set_score("1", "Good")
    window.save_and_move(1)
    window.close()
    service = RatingService(Project("p", tmp_path))
    (rating,) = service.load_all_ratings()
    assert rating.scores == {"1": "Good"}
    assert "history" not in service.rating_to_flat_dataframe(rating).columns


# ------------------------------------------------------------- several windows
def test_two_windows_on_one_item_keep_both_visits(tmp_path) -> None:
    first, second = _window(tmp_path), _window(tmp_path)
    first.set_score("1", "Good")
    first.save()
    assert second.rating_saved_elsewhere("SUB001")
    second.set_score("1", "Poor")
    second.save()
    assert first.rating_saved_elsewhere("SUB001")
    first.close()
    second.close()

    one, two = _history(tmp_path)
    assert one["id"] != two["id"] and one["leave"] and two["leave"]
    assert _changes(one["saves"][0]) == [("scores.1", None, "Good")]
    assert _changes(two["saves"][0]) == [("scores.1", "Good", "Poor")]


def test_a_visit_elsewhere_is_no_change_of_the_rating(tmp_path) -> None:
    """The other window only looked and left: saving here must not ask."""

    first, second = _window(tmp_path), _window(tmp_path)
    first.set_score("1", "Good")
    first.save()
    second.rating_saved_elsewhere("SUB001")
    second.move(1)
    assert not first.rating_saved_elsewhere("SUB001")
    first.set_score("1", "Fair")
    first.save()
    first.close()
    assert len(_history(tmp_path)) == 2


def test_replacing_what_another_window_saved_says_what_was_replaced(tmp_path) -> None:
    first, second = _window(tmp_path), _window(tmp_path)
    first.set_score("1", "Good")
    first.save()
    second.set_score("1", "Poor")
    with pytest.raises(RatingChangedElsewhereError):
        second.save()
    assert len(_history(tmp_path)) == 1  # the refused save left no trace
    second.save(overwrite=True)
    second.close()
    (save,) = _history(tmp_path)[1]["saves"]
    assert _changes(save) == [("scores.1", "Good", "Poor")]


# ------------------------------------------------- failures and damaged entries
def test_a_busy_project_delays_the_visit_and_loses_nothing(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr("core.rating_service.VISIT_LOCK_WAIT_SECONDS", 0.0)
    window = _window(tmp_path)
    window.set_score("1", "Good")
    window.save()
    code = (
        "import sys, time; sys.path.insert(0, sys.argv[1])\n"
        "from core.rating_write_lock import rating_write_lock\n"
        "with rating_write_lock(sys.argv[2]):\n"
        "    print('locked', flush=True); sys.stdin.readline()\n"
    )
    other = subprocess.Popen(
        [sys.executable, "-c", code, str(ROOT), str(_file(tmp_path))],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True,
    )
    try:
        assert other.stdout.readline().strip() == "locked"
        assert window.move(1)
        assert window.visit_problem
        assert "leave" not in _history(tmp_path)[0]
    finally:
        other.communicate("\n", timeout=30)
    window.move(1)
    assert not window.visit_problem
    (visit,) = _history(tmp_path)
    assert visit["leave"] and visit["saves"]


def test_a_full_disk_leaves_the_file_and_the_window_as_they_were(tmp_path, monkeypatch) -> None:
    window = _window(tmp_path)
    window.set_score("1", "Good")
    window.save()
    before = _file(tmp_path).read_bytes()

    def full(_descriptor):
        raise OSError(28, "No space left on device")

    window.set_score("1", "Poor")
    with monkeypatch.context() as patch:
        patch.setattr("utils.file_utils.os.fsync", full)
        with pytest.raises(OSError):
            window.save()
        window.discard_changes()
        window.move(1)
        assert "No space left" in window.visit_problem
    assert _file(tmp_path).read_bytes() == before
    assert [path.name for path in _file(tmp_path).parent.iterdir()] == [_file(tmp_path).name]
    window.close()
    assert _history(tmp_path)[0]["leave"]


def test_a_rating_saved_past_the_lock_is_not_replaced(tmp_path, monkeypatch) -> None:
    """A network drive that does not pass locks on: another computer saves
    between reading the file here and replacing it."""

    window = _window(tmp_path)
    window.set_score("1", "Good")
    window.save()
    newer = {**_payload(tmp_path), "notes": "from the other computer"}
    real_mkstemp = __import__("tempfile").mkstemp

    def interleaved(*args, **kwargs):
        temporary = real_mkstemp(*args, **kwargs)
        other = _file(tmp_path).with_suffix(".other")
        other.write_text(json.dumps(newer), encoding="utf-8")
        os.replace(other, _file(tmp_path))
        return temporary

    with monkeypatch.context() as patch:
        patch.setattr("utils.file_utils.tempfile.mkstemp", interleaved)
        window.move(1)
        assert window.visit_problem
        window.move(-1)
        window.set_score("1", "Poor")
        newer["notes"] = "and once more"
        with pytest.raises(RatingChangedElsewhereError):
            window.save()
    assert _payload(tmp_path)["notes"] == "and once more"
    window.save(overwrite=True)
    window.close()
    assert _payload(tmp_path)["notes"] != "and once more"
    assert len(_history(tmp_path)) == 2


@pytest.mark.parametrize("damaged", ["text", {"a": 1}, 7, [None, "x", {"id": ["?"]}, {"id": "abc"}]])
def test_a_damaged_history_is_kept_and_stops_nothing(tmp_path, damaged) -> None:
    window = _window(tmp_path)
    window.set_score("1", "Good")
    window.save()
    window.close()
    payload = _payload(tmp_path)
    payload["history"] = damaged
    _file(tmp_path).write_text(json.dumps(payload), encoding="utf-8")

    window = _window(tmp_path)
    window.move(1)
    window.move(-1)
    window.set_score("1", "Poor")
    window.save()
    window.close()
    history = _history(tmp_path)
    kept = damaged if isinstance(damaged, list) else [{"unreadable": damaged}]
    assert history[: len(kept)] == kept
    assert len(history) == len(kept) + 2
    assert _payload(tmp_path)["scores"]["1"]["value"] == "Poor"


def test_a_file_that_is_not_the_rating_is_left_alone(tmp_path) -> None:
    window = _window(tmp_path)
    window.set_score("1", "Good")
    window.save()
    for content in ("", "{broken", "[]", json.dumps({**_payload(tmp_path), "easyqcid": "SUB009"})):
        _file(tmp_path).write_text(content, encoding="utf-8")
        window.record_visits(False)
        assert window.visit_problem
        assert _file(tmp_path).read_text(encoding="utf-8") == content
        window.record_visits(True)
    _file(tmp_path).unlink()
    window.close()
    assert not _file(tmp_path).exists()  # a deleted rating does not come back


def test_saving_without_visits_keeps_the_history(tmp_path) -> None:
    window = _window(tmp_path)
    window.set_score("1", "Good")
    window.save()
    window.close()
    before = _history(tmp_path)
    service = RatingService(Project("p", tmp_path))
    rating = service.load_rating(_file(tmp_path))
    rating.notes = "by a script"
    rating.module_payload.pop("history")
    service.save_rating(rating)
    assert _payload(tmp_path)["notes"] == "by a script"
    assert _history(tmp_path) == before


def test_older_files_get_their_history_from_the_first_change_on(tmp_path) -> None:
    window = _window(tmp_path)
    window.set_score("1", "Good")
    window.save()
    window.close()
    payload = _payload(tmp_path)
    del payload["history"]
    payload["time"] = "2025-01-02 03:04:05"
    payload["scores"]["1"]["value"] = "Fair"
    _file(tmp_path).write_text(json.dumps(payload), encoding="utf-8")

    window = _window(tmp_path)
    window.set_score("1", "Good")
    window.save()
    window.close()
    (visit,) = _history(tmp_path)
    assert _changes(visit["saves"][0]) == [("scores.1", "Fair", "Good")]
    assert visit["saves"][0]["before"]["time"] == "2025-01-02 03:04:05"


def test_changes_ignore_number_and_text_spelling_and_list_removed_items() -> None:
    old = {"scores": {"1": {"value": 3, "label": "a"}, "2": {"value": "1", "label": "gone"}},
           "tags": {"1": {"value": True, "label": "t"}}, "notes": None}
    new = {"scores": {"1": {"value": "3", "label": "a"}}, "tags": {}, "notes": ""}
    assert [(x["field"], x["label"], x["from"], x["to"]) for x in rating_changes(old, new)] == [
        ("scores.2", "gone", "1", None), ("tags.1", "t", True, False),
    ]


def test_merging_updates_a_visit_in_its_place() -> None:
    stored = [{"id": "a", "enter": "1"}, {"id": "b", "enter": "2", "leave": "3"}]
    merged = merged_history(stored, [{"id": "a", "enter": "1", "leave": "9"}, {"id": "c", "enter": "4"}])
    assert [entry["id"] for entry in merged] == ["a", "b", "c"]
    assert merged[0]["leave"] == "9"
    assert "leave" not in stored[0]


def test_windows_waits_for_a_reader_before_replacing(tmp_path, monkeypatch) -> None:
    target = tmp_path / "a.json"
    target.write_text("old", encoding="utf-8")
    real, refusals = os.replace, [True, True]

    def replace(source, destination):
        if refusals:
            refusals.pop()
            raise PermissionError(13, "in use")
        real(source, destination)

    monkeypatch.setattr("utils.file_utils.os.replace", replace)
    # Where nobody waits (the setting off, as it is outside Windows): a real refusal.
    monkeypatch.setattr("utils.file_utils._REPLACES_WAIT_FOR_READERS", False)
    with pytest.raises(PermissionError):
        FileUtils.atomic_write(target, "new")
    assert target.read_text(encoding="utf-8") == "old"
    monkeypatch.setattr("utils.file_utils._REPLACES_WAIT_FOR_READERS", True)
    FileUtils.atomic_write(target, "new")
    assert target.read_text(encoding="utf-8") == "new"


# ----------------------------------------------------------- separate processes
_RATER_PROCESS = """
import sys, random
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from core.qc_workflow_service import QcWorkflowService
from core.rating_service import RatingChangedElsewhereError
from tests.test_core.test_qc_workflow_service import _FakeExecutor, _module, _subjects
folder, name, rounds = Path(sys.argv[2]), sys.argv[3], int(sys.argv[4])
pick = random.Random(name)
print("ready", flush=True)
for number in range(rounds):
    window = QcWorkflowService(_module(), _subjects(), rating_dir=folder, code_executor=_FakeExecutor())
    window.record_visits(True)
    if number % 3 != 2:
        window.set_score("1", pick.choice(["Poor", "Fair", "Good"]))
        window.set_notes(f"{name}-{number}")
        try:
            window.save()
        except RatingChangedElsewhereError:
            window.save(overwrite=True)
    window.close()
    assert not window.visit_problem, window.visit_problem
"""


def _rater_process(tmp_path, name: str, rounds: int) -> subprocess.Popen:
    process = subprocess.Popen(
        [sys.executable, "-c", _RATER_PROCESS, str(ROOT), str(_file(tmp_path).parent), name, str(rounds)],
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
    )
    # The logger may say something first; the output ends if the start fails.
    lines = iter(process.stdout.readline, "")
    assert any(line.strip() == "ready" for line in lines), "the program did not start"
    return process


def test_several_programs_on_one_rating_lose_no_visit_and_no_save(tmp_path) -> None:
    window = _window(tmp_path)
    window.set_score("1", "Good")
    window.save()
    window.close()
    rounds = 12
    processes = [_rater_process(tmp_path, name, rounds) for name in ("a", "b", "c")]
    for process in processes:
        output, _ = process.communicate(timeout=120)
        assert process.returncode == 0, output

    history = _history(tmp_path)
    assert len(history) == 1 + 3 * rounds
    assert all(visit["leave"] for visit in history)
    notes = [
        change["to"]
        for visit in history for save in visit.get("saves", ())
        for change in save["changes"] if change["field"] == "notes"
    ]
    expected = [f"{name}-{i}" for name in "abc" for i in range(rounds) if i % 3 != 2]
    assert sorted(notes) == sorted(expected)
    # Each save starts from the one before it: none was built on an old state.
    steps = sorted(
        ((change["from"], change["to"])
         for visit in history for save in visit.get("saves", ())
         for change in save["changes"] if change["field"] == "notes"),
    )
    follows = dict(steps)
    chain, at = [], ""
    while at in follows:
        at = follows[at]
        chain.append(at)
    assert sorted(chain) == sorted(expected) and chain[-1] == _payload(tmp_path)["notes"]


@pytest.mark.skipif(not hasattr(signal, "SIGKILL"), reason="needs SIGKILL")
def test_killing_easyqc_at_any_moment_leaves_a_whole_file(tmp_path) -> None:
    pick = random.Random(7)
    seen = 0
    for number in range(4):
        process = _rater_process(tmp_path, f"k{number}", 100000)
        time.sleep(pick.uniform(0.15, 0.5))
        process.send_signal(signal.SIGKILL)
        process.communicate(timeout=30)
        history = _history(tmp_path)  # parses, and nothing recorded earlier is gone
        assert len(history) >= seen
        seen = len(history)
        window = _window(tmp_path)  # and rating goes on
        window.set_notes(f"after {number}")
        window.save()
        window.close()
        assert _payload(tmp_path)["notes"] == f"after {number}"
    assert len(RatingService(Project("p", tmp_path)).load_all_ratings()) == 1
