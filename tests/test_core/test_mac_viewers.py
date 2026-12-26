"""Freeview crashes on a Mac when it opens with the pointer on another screen."""

from __future__ import annotations

import os
import sys
import time
from types import SimpleNamespace

import pytest

from core import mac_viewers
from core.code_executor import CodeExecutor
from core.command_output import CommandOutputJournal
from core.mac_viewers import FreeviewGuard, MacScreens, _Point, _Rect, running_members


class _Screens:
    """Two screens; notes when the pointer is moved to the main one and back."""

    def __init__(self, *, count: int = 2, on_main: bool = False) -> None:
        self.count = count
        self.on_main = on_main
        self.moves: list[str] = []

    def several(self) -> bool:
        return self.count > 1

    def pointer_to_main(self):
        if self.on_main:
            return None
        self.moves.append("main")
        self.on_main = True
        return "before"

    def pointer_back(self, moved) -> None:
        assert moved == "before"
        self.moves.append("back")
        self.on_main = False


class _Mac:
    """What runs in the watched groups; the test sets it."""

    def __init__(self) -> None:
        self.running: dict[int, tuple[int, str]] = {}
        self.opened: set[int] = set()
        self.lists = 0

    def members(self, groups):
        self.lists += 1
        return {
            pid: member for pid, member in self.running.items() if member[0] in groups
        }

    def has_opened(self, pid):
        return pid in self.opened


FREEVIEW = "/Applications/freesurfer/7.3.2/Freeview.app/Contents/MacOS/freeview"


def _guard(screens, mac) -> FreeviewGuard:
    return FreeviewGuard(screens, mac, mac.members)


def _until(condition) -> None:
    deadline = time.monotonic() + 5
    while not condition():
        assert time.monotonic() < deadline
        time.sleep(0.005)


def test_the_pointer_is_on_the_main_screen_only_while_freeview_opens() -> None:
    screens, mac = _Screens(), _Mac()
    guard = _guard(screens, mac)
    mac.running = {500: (500, "/bin/bash")}

    guard.watch(500, "source setup.sh && freeview -v a.mgz")
    _until(lambda: mac.lists > 2)
    assert screens.moves == []  # the script still sets things up

    mac.running[501] = (500, FREEVIEW)
    _until(lambda: screens.moves == ["main"])
    lists = mac.lists
    _until(lambda: mac.lists > lists + 2)
    assert screens.moves == ["main"]

    mac.opened.add(501)
    _until(lambda: screens.moves == ["main", "back"])
    _until(lambda: guard._thread is None)


def test_the_pointer_comes_back_when_freeview_ends_while_opening() -> None:
    screens, mac = _Screens(), _Mac()
    guard = _guard(screens, mac)
    mac.running = {501: (500, FREEVIEW)}
    guard.watch(500, ["freeview", "-v", "a.mgz"])
    _until(lambda: screens.moves == ["main"])

    mac.running = {}

    _until(lambda: screens.moves == ["main", "back"])
    _until(lambda: guard._thread is None)


def test_the_pointer_comes_back_when_freeview_never_opens(monkeypatch) -> None:
    monkeypatch.setattr(mac_viewers, "_OPEN_LIMIT", 0.1)
    screens, mac = _Screens(), _Mac()
    guard = _guard(screens, mac)
    mac.running = {501: (500, FREEVIEW)}

    guard.watch(500, "freeview")

    _until(lambda: guard._thread is None)
    assert screens.moves == ["main", "back"]


def test_two_freeviews_share_one_move() -> None:
    screens, mac = _Screens(), _Mac()
    guard = _guard(screens, mac)
    mac.running = {501: (500, FREEVIEW), 601: (600, FREEVIEW)}
    guard.watch(500, "freeview a")
    guard.watch(600, "freeview b")
    _until(lambda: screens.moves == ["main"])

    mac.opened.add(501)
    lists = mac.lists
    _until(lambda: mac.lists > lists + 3)
    assert screens.moves == ["main"]

    mac.opened.add(601)
    _until(lambda: screens.moves == ["main", "back"])


@pytest.mark.parametrize(
    ("command", "screens"),
    [
        ("fsleyes a.nii.gz", _Screens()),
        ("freeview -v a.mgz", _Screens(count=1)),
    ],
    ids=["another-viewer", "one-screen"],
)
def test_nothing_is_watched_without_need(command, screens) -> None:
    mac = _Mac()
    guard = _guard(screens, mac)

    guard.watch(500, command)

    assert guard._thread is None
    assert mac.lists == 0


def test_a_pointer_on_the_main_screen_is_left_alone() -> None:
    screens, mac = _Screens(on_main=True), _Mac()
    guard = _guard(screens, mac)
    mac.running = {501: (500, FREEVIEW)}
    guard.watch(500, "freeview")
    _until(lambda: mac.lists > 2)
    mac.opened.add(501)
    _until(lambda: guard._thread is None)

    assert screens.moves == []


def test_a_failure_is_logged_and_the_next_freeview_is_watched_again(
    monkeypatch,
) -> None:
    logged = []
    monkeypatch.setattr(
        mac_viewers, "log_error", lambda message, *_a, **_k: logged.append(message)
    )
    screens, mac = _Screens(), _Mac()
    guard = _guard(screens, mac)

    def refuse(_groups):
        raise OSError("no list")

    guard._members = refuse
    guard.watch(500, "freeview")
    _until(lambda: guard._thread is None)
    assert len(logged) == 1 and "no list" in logged[0]

    guard._members = mac.members
    mac.running = {601: (600, FREEVIEW)}
    guard.watch(600, "freeview")
    _until(lambda: screens.moves == ["main"])
    mac.opened.add(601)
    _until(lambda: guard._thread is None)


@pytest.mark.skipif(os.name == "nt", reason="runs a POSIX command")
def test_every_started_command_is_shown_to_the_guard(tmp_path) -> None:
    seen = []
    executor = CodeExecutor(
        shell_enabled=True,
        command_output_journal=CommandOutputJournal(log_root=tmp_path / "journal"),
        freeview_guard=SimpleNamespace(watch=lambda *call: seen.append(call)),
    )
    process = executor.start_command("true")

    assert seen == [(process.pid, "true")]


def test_running_members_reads_a_process_listing() -> None:
    listing = (
        "  501   500 S    /bin/bash\n"
        f"  502   500 U+   {FREEVIEW}\n"
        "  503   500 Z    (freeview)\n"
        f"  504   500 UE   {FREEVIEW}\n"
        "  505   505 Ss   /usr/bin/other\n"
    )

    assert running_members(listing, {500}) == {
        501: (500, "/bin/bash"),
        502: (500, FREEVIEW),
    }


class _TwoScreens(MacScreens):
    """A main screen and a taller one on its left, as on the reported Mac."""

    def __init__(self, x: float, y: float) -> None:
        self.at = _Point(x, y)

    _graphics = SimpleNamespace(CGAssociateMouseAndMouseCursorPosition=lambda _on: 0)

    def _main(self):
        return _Rect(0, 0, 1920, 1080)

    def _bounds(self):
        return [self._main(), _Rect(-1440, -700, 1440, 2560)]

    def _pointer(self):
        return self.at

    def _move(self, point):
        self.at = point


def test_the_pointer_returns_to_its_place_with_the_hands_own_movement() -> None:
    screens = _TwoScreens(-700, 1200)

    moved = screens.pointer_to_main()
    assert (screens.at.x, screens.at.y) == (960, 540)
    screens.at = _Point(970, 535)
    screens.pointer_back(moved)

    assert (screens.at.x, screens.at.y) == (-690, 1195)


def test_the_pointer_returns_to_its_place_when_the_movement_leaves_the_screens() -> None:
    screens = _TwoScreens(-1435, 100)

    moved = screens.pointer_to_main()
    screens.at = _Point(200, 540)
    screens.pointer_back(moved)

    assert (screens.at.x, screens.at.y) == (-1435, 100)


def test_a_pointer_the_user_took_away_is_not_moved_again() -> None:
    screens = _TwoScreens(-700, 100)

    moved = screens.pointer_to_main()
    screens.at = _Point(-20, 50)
    screens.pointer_back(moved)

    assert (screens.at.x, screens.at.y) == (-20, 50)


def test_the_pointer_on_the_main_screen_needs_no_move() -> None:
    assert _TwoScreens(5, 5).pointer_to_main() is None


@pytest.mark.skipif(sys.platform != "darwin", reason="asks macOS itself")
def test_macos_answers_the_calls_that_are_used() -> None:
    screens = MacScreens()
    assert isinstance(screens.several(), bool)
    main, pointer = screens._main(), screens._pointer()
    assert main.width > 0 and main.height > 0
    # Moved to where it is: the call is made, and nobody notices.
    screens._move(pointer)
    after = screens._pointer()
    assert (round(after.x), round(after.y)) == (round(pointer.x), round(pointer.y))

    assert mac_viewers.MacApplications().has_opened(os.getpid()) in (True, False)
    group = os.getpgid(0)
    assert os.getpid() in mac_viewers.list_running_members({group})
