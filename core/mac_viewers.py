"""What viewers need on macOS.

FreeSurfer's Freeview crashes while it opens when the mouse pointer is on
another screen than the main one (versions 7.3.2 and 7.4.1, and the source of
December 2026). Qt gives a new window the screen of the pointer; Freeview's
main window is moved there before it is complete, and its ``moveEvent`` reads
a member that is not set yet. A crashed Freeview often stays "exiting": it
shows no window, keeps its icon in the Dock, and no signal reaches it.
``FreeviewGuard`` keeps the pointer on the main screen for that moment.
"""

from __future__ import annotations

import ctypes
import subprocess
import threading
import time
from collections.abc import Collection
from functools import cached_property

from utils.logger import log_error

_FRAMEWORKS = "/System/Library/Frameworks/"
_OBJC = "/usr/lib/libobjc.A.dylib"
_APPKIT = _FRAMEWORKS + "AppKit.framework/AppKit"
_CORE_GRAPHICS = _FRAMEWORKS + "CoreGraphics.framework/CoreGraphics"
_CORE_FOUNDATION = _FRAMEWORKS + "CoreFoundation.framework/CoreFoundation"

_LIST_PROCESSES = ("/bin/ps", "-axo", "pid=,pgid=,stat=,comm=")
_LIST_TIMEOUT = 2.0

_FREEVIEW = "freeview"
_CHECK_INTERVAL = 0.03
# Seconds a command gets to start Freeview (it may set up FreeSurfer first),
# and Freeview to open.
_START_LIMIT = 10.0
_OPEN_LIMIT = 5.0


def running_members(listing: str, groups: Collection[int]) -> dict[int, tuple[int, str]]:
    """``{pid: (group, program)}`` of ``groups`` in a ``ps`` listing.

    Left out are processes that have ended (``Z``) or are exiting (``E``).
    """

    members = {}
    for line in listing.splitlines():
        fields = line.split(None, 3)
        if len(fields) < 4 or "Z" in fields[2] or "E" in fields[2]:
            continue
        group = int(fields[1])
        if group in groups:
            members[int(fields[0])] = (group, fields[3].strip())
    return members


def list_running_members(groups: Collection[int]) -> dict[int, tuple[int, str]]:
    """The processes that run now in these process groups."""

    listing = subprocess.run(
        _LIST_PROCESSES,
        capture_output=True,
        text=True,
        errors="replace",
        timeout=_LIST_TIMEOUT,
        check=True,
        close_fds=False,  # lets Python start it without copying this process
    ).stdout
    return running_members(listing, groups)


class _Point(ctypes.Structure):
    _fields_ = [("x", ctypes.c_double), ("y", ctypes.c_double)]


class _Rect(ctypes.Structure):
    _fields_ = [
        ("x", ctypes.c_double),
        ("y", ctypes.c_double),
        ("width", ctypes.c_double),
        ("height", ctypes.c_double),
    ]

    def holds(self, point: _Point) -> bool:
        return (
            self.x <= point.x < self.x + self.width
            and self.y <= point.y < self.y + self.height
        )


class MacScreens:
    """Screens and mouse pointer. Needs no permission of the user."""

    @cached_property
    def _graphics(self):
        graphics = ctypes.CDLL(_CORE_GRAPHICS)
        display = ctypes.c_uint32
        graphics.CGMainDisplayID.restype = display
        graphics.CGMainDisplayID.argtypes = []
        graphics.CGGetActiveDisplayList.restype = ctypes.c_int32
        graphics.CGGetActiveDisplayList.argtypes = [
            ctypes.c_uint32,
            ctypes.POINTER(display),
            ctypes.POINTER(ctypes.c_uint32),
        ]
        graphics.CGDisplayBounds.restype = _Rect
        graphics.CGDisplayBounds.argtypes = [display]
        graphics.CGEventCreate.restype = ctypes.c_void_p
        graphics.CGEventCreate.argtypes = [ctypes.c_void_p]
        graphics.CGEventGetLocation.restype = _Point
        graphics.CGEventGetLocation.argtypes = [ctypes.c_void_p]
        graphics.CGWarpMouseCursorPosition.restype = ctypes.c_int32
        graphics.CGWarpMouseCursorPosition.argtypes = [_Point]
        graphics.CGAssociateMouseAndMouseCursorPosition.restype = ctypes.c_int32
        graphics.CGAssociateMouseAndMouseCursorPosition.argtypes = [ctypes.c_uint32]
        return graphics

    @cached_property
    def _foundation(self):
        foundation = ctypes.CDLL(_CORE_FOUNDATION)
        foundation.CFRelease.restype = None
        foundation.CFRelease.argtypes = [ctypes.c_void_p]
        return foundation

    def _bounds(self) -> list[_Rect]:
        displays = (ctypes.c_uint32 * 16)()
        count = ctypes.c_uint32()
        if self._graphics.CGGetActiveDisplayList(16, displays, ctypes.byref(count)):
            raise OSError("macOS does not list the screens")
        return [
            self._graphics.CGDisplayBounds(display)
            for display in displays[: count.value]
        ]

    def _main(self) -> _Rect:
        return self._graphics.CGDisplayBounds(self._graphics.CGMainDisplayID())

    def _pointer(self) -> _Point:
        event = self._graphics.CGEventCreate(None)
        if not event:
            raise OSError("macOS does not tell where the pointer is")
        try:
            return self._graphics.CGEventGetLocation(event)
        finally:
            self._foundation.CFRelease(event)

    def _move(self, point: _Point) -> None:
        if self._graphics.CGWarpMouseCursorPosition(point):
            raise OSError("macOS does not move the pointer")

    def several(self) -> bool:
        return len(self._bounds()) > 1

    def pointer_to_main(self) -> tuple[_Point, _Point] | None:
        """Put the pointer on the main screen; None when it is there.

        Returns where it was and where it is now, for ``pointer_back``.
        """

        main, before = self._main(), self._pointer()
        if main.holds(before):
            return None
        now = _Point(main.x + main.width / 2, main.y + main.height / 2)
        self._move(now)
        return before, now

    def pointer_back(self, moved: tuple[_Point, _Point]) -> None:
        """Undo ``pointer_to_main``, keeping what the hand moved meanwhile."""

        before, put = moved
        pointer = self._pointer()
        if not self._main().holds(pointer):
            return  # the user took it to another screen
        target = _Point(before.x + pointer.x - put.x, before.y + pointer.y - put.y)
        if not any(bounds.holds(target) for bounds in self._bounds()):
            target = before
        self._move(target)
        # Without this the pointer ignores the mouse for a moment.
        self._graphics.CGAssociateMouseAndMouseCursorPosition(1)


class MacApplications:
    """What AppKit knows about a running application."""

    @cached_property
    def _objc(self):
        objc = ctypes.CDLL(_OBJC)
        ctypes.CDLL(_APPKIT)  # registers the class used below
        for name, result, arguments in (
            ("objc_getClass", ctypes.c_void_p, [ctypes.c_char_p]),
            ("sel_registerName", ctypes.c_void_p, [ctypes.c_char_p]),
            ("objc_autoreleasePoolPush", ctypes.c_void_p, []),
            ("objc_autoreleasePoolPop", None, [ctypes.c_void_p]),
        ):
            function = getattr(objc, name)
            function.restype, function.argtypes = result, arguments
        return objc

    def has_opened(self, pid: int) -> bool:
        """``isFinishedLaunching`` of the application with this pid."""

        objc = self._objc
        # objc_msgSend must be called with the exact types of the method.
        pointer, message = ctypes.c_void_p, ("objc_msgSend", objc)
        find = ctypes.CFUNCTYPE(pointer, pointer, pointer, ctypes.c_int)(message)
        ask = ctypes.CFUNCTYPE(ctypes.c_bool, pointer, pointer)(message)
        pool = objc.objc_autoreleasePoolPush()
        try:
            application = find(
                objc.objc_getClass(b"NSRunningApplication"),
                objc.sel_registerName(b"runningApplicationWithProcessIdentifier:"),
                pid,
            )
            return bool(application) and ask(
                application, objc.sel_registerName(b"isFinishedLaunching")
            )
        finally:
            objc.objc_autoreleasePoolPop(pool)


class FreeviewGuard:
    """Keeps the pointer on the main screen while a Freeview opens.

    See the module's text. The pointer goes back to where it was as soon as
    Freeview has opened, usually within a second. Nothing is done with one
    screen, or while the pointer is on the main one.
    """

    def __init__(
        self,
        screens: MacScreens | None = None,
        applications: MacApplications | None = None,
        members=list_running_members,
    ) -> None:
        self._screens = screens or MacScreens()
        self._applications = applications or MacApplications()
        self._members = members
        self._lock = threading.Lock()
        # Process groups to look at, with the time until which.
        self._groups: dict[int, float] = {}
        self._thread: threading.Thread | None = None

    def watch(self, group: int, command: object) -> None:
        """A command was started as process group ``group``."""

        if _FREEVIEW not in str(command).lower():
            return
        try:
            if not self._screens.several():
                return
        except (OSError, AttributeError) as exc:
            self._report(exc)
            return
        with self._lock:
            self._groups[group] = time.monotonic() + _START_LIMIT
            if self._thread is None:
                self._thread = threading.Thread(
                    target=self._run, name="freeview-guard", daemon=True
                )
                self._thread.start()

    def _run(self) -> None:
        opening_since: dict[int, tuple[int, float]] = {}  # group: (pid, time)
        moved = None
        try:
            while True:
                with self._lock:
                    groups = dict(self._groups)
                now = time.monotonic()
                running = {
                    group: pid
                    for pid, (group, program) in self._members(groups).items()
                    if program.rpartition("/")[2] == _FREEVIEW
                }
                opening = False
                for group, until in groups.items():
                    if group in running:
                        pid, since = opening_since.setdefault(
                            group, (running[group], now)
                        )
                        over = now - since > _OPEN_LIMIT or (
                            self._applications.has_opened(pid)
                        )
                        opening = opening or not over
                    else:
                        over = group in opening_since or now > until
                    if over:
                        with self._lock:
                            self._groups.pop(group, None)
                if opening and moved is None:
                    moved = self._screens.pointer_to_main()
                elif not opening and moved is not None:
                    back, moved = moved, None
                    self._screens.pointer_back(back)
                with self._lock:
                    if not self._groups:
                        self._thread = None
                        return
                time.sleep(_CHECK_INTERVAL)
        except (OSError, AttributeError, subprocess.SubprocessError) as exc:
            with self._lock:
                self._groups.clear()
                self._thread = None
            self._report(exc)

    @staticmethod
    def _report(exc: Exception) -> None:
        log_error(
            "The mouse pointer could not be kept on the main screen while "
            f"Freeview opened: {exc}",
            "FreeviewGuard",
            show_popup=False,
        )
