"""The log inside each rating file: when the item was opened and left, and what
every save changed.

It is the file's ``history``, one entry per visit, in the order written::

    {"id": "5f0c2a9e",
     "enter": "2026-12-23 10:03:52",
     "leave": "2026-12-23 10:05:10",
     "saves": [
         {"time": "2026-12-23 10:04:15",
          "changes": [{"field": "scores.1", "label": "headmotion",
                       "from": "2", "to": "4"}],
          "before": {"time": "2026-12-20 09:12:40", "code_exe": {...}}}]}

``leave`` is missing when EasyQC ended without leaving the item (a crash, a
power cut). ``saves`` is missing when nothing was saved. ``before`` is what a
save replaced and the file no longer says elsewhere: when the earlier rating
was saved and, if scores or tags changed, what it was given on. Together with
the changes, every earlier state can be worked out from the present one.

The history is not part of the rating: it does not count when EasyQC checks
whether a rating was changed elsewhere, and nothing in it can stop a rating
from being read or saved.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from copy import deepcopy
from datetime import datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

from core.rating_write_lock import RatingWriteBusyError
from utils.file_utils import FileUtils


HISTORY_KEY = "history"
# What the scores and tags were given on (see ``QcWorkflowService.save``).
_EVIDENCE = ("code_exe", "viewer_record", "easyqc_version")


def _now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _entries(payload: Mapping[str, Any] | None, section: str) -> Mapping[str, Any]:
    entries = (payload or {}).get(section)
    return entries if isinstance(entries, Mapping) else {}


def _value(entry: Any) -> Any:
    return entry.get("value") if isinstance(entry, Mapping) else entry


def rating_changes(
    old: Mapping[str, Any] | None,
    new: Mapping[str, Any],
) -> list[dict[str, Any]]:
    """What differs between two rating payloads: scores, tags and the note.

    ``old`` is None for the first save; an unset score is None, an unchecked
    tag False and no note "".
    """

    changes: list[dict[str, Any]] = []
    for section in ("scores", "tags"):
        before, after = _entries(old, section), _entries(new, section)
        for key in dict.fromkeys((*after, *before)):
            was, now = _value(before.get(key)), _value(after.get(key))
            if section == "tags":
                was, now = bool(was), bool(now)
            # Files written by hand or by older tools may hold 1 for "1".
            if was == now or (None not in (was, now) and str(was) == str(now)):
                continue
            entry = after.get(key, before.get(key))
            label = entry.get("label") if isinstance(entry, Mapping) else None
            changes.append(
                {"field": f"{section}.{key}", "label": label, "from": was, "to": now}
            )
    was, now = (old or {}).get("notes") or "", new.get("notes") or ""
    if was != now:
        changes.append({"field": "notes", "from": was, "to": now})
    return changes


def save_entry(old: Mapping[str, Any] | None, new: Mapping[str, Any]) -> dict[str, Any]:
    """The history's record of one save, from the payloads before and after."""

    changes = rating_changes(old, new)
    entry: dict[str, Any] = {"time": new.get("time"), "changes": changes}
    if old is not None:
        before = {"time": old.get("time")}
        if any(change["field"] != "notes" for change in changes):
            before.update({key: old[key] for key in _EVIDENCE if old.get(key)})
        entry["before"] = before
    return entry


def merged_history(stored: Any, visits: list[dict[str, Any]]) -> list[Any]:
    """``stored`` (what the file has now) with ``visits`` added or brought up to date.

    Entries of other windows, and anything written there by hand, stay.
    """

    if stored is None:
        history = []
    elif isinstance(stored, list):
        history = list(stored)
    else:
        history = [{"unreadable": stored}]
    places = {
        entry["id"]: index
        for index, entry in enumerate(history)
        if isinstance(entry, Mapping) and isinstance(entry.get("id"), str)
    }
    for visit in visits:
        entry = {key: visit[key] for key in ("id", "enter", "leave", "saves") if key in visit}
        if entry["id"] in places:
            history[places[entry["id"]]] = entry
        else:
            history.append(entry)
    return history


def read_history(path: Path) -> list[Any]:
    """The history in a rating file as it is now; empty without a file or history."""

    try:
        payload = FileUtils.safe_json_load(path)
    except FileNotFoundError:
        return []
    history = payload.get(HISTORY_KEY) if isinstance(payload, dict) else None
    return history if isinstance(history, list) else []


class VisitLog:
    """The visits of one QC window, until they are in the rating files.

    ``store(easyqcid, visits)`` writes them into an item's file and returns
    False when it has none: a visit alone is no rating, so no file is made
    for it. Those visits wait here for the item's first save. Visits that
    could not be written (file locked, disk full) are tried again when the
    next item is left and when the window closes. Leaving an item never
    fails; ``problem`` says why something is still unwritten.
    """

    def __init__(self, store: Callable[[str, list[dict[str, Any]]], bool]) -> None:
        self._store = store
        self._easyqcid = ""
        self._visit: dict[str, Any] | None = None
        self._waiting: dict[str, list[dict[str, Any]]] = {}
        self._due: list[str] = []
        self.problem = ""

    def enter(self, easyqcid: str) -> None:
        self._easyqcid = easyqcid
        self._visit = {"id": uuid4().hex[:8], "enter": _now()}

    def leave(self) -> None:
        visit, self._visit = self._visit, None
        if visit is None:
            return
        if "leave" not in visit:  # else written with the save that ended it
            visit["leave"] = _now()
            self._waiting.setdefault(self._easyqcid, []).append(visit)
            self._due = [self._easyqcid, *(x for x in self._due if x != self._easyqcid)]
        self._write_due()

    def stay(self) -> None:
        """Moving on failed after a save that was to end the visit."""

        if self._visit is not None:
            self._visit.pop("leave", None)

    def for_save(self, easyqcid: str, *, leaving: bool) -> list[dict[str, Any]]:
        """Copies of what the item's file gets with a save; the visit is last."""

        if self._visit is None:
            self.enter(easyqcid)
        visits = deepcopy([*self._waiting.get(easyqcid, ()), self._visit])
        visits[-1].pop("leave", None)
        if leaving:
            visits[-1]["leave"] = _now()
        return visits

    def saved(self, easyqcid: str, visits: list[dict[str, Any]]) -> None:
        """The save with ``visits`` succeeded."""

        self._visit = visits[-1]
        self._waiting.pop(easyqcid, None)
        self._due = [x for x in self._due if x != easyqcid]

    def _write_due(self) -> None:
        self.problem = ""
        for easyqcid in tuple(self._due):
            try:
                written = self._store(easyqcid, self._waiting[easyqcid])
            except RatingWriteBusyError as exc:
                self.problem = str(exc)
                return  # the whole project is busy; do not wait once per item
            except (OSError, RuntimeError, ValueError) as exc:
                self.problem = str(exc)
                continue
            self._due.remove(easyqcid)
            if written:
                del self._waiting[easyqcid]


__all__ = [
    "HISTORY_KEY",
    "VisitLog",
    "merged_history",
    "rating_changes",
    "read_history",
    "save_entry",
]
