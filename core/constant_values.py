"""Work out the values of project constants that are built on each other.

A constant may use other constants and ``{project_dir}``, the folder of the
project, in the three spellings commands use: ``{NAME}``, ``${NAME}`` and
``$NAME``. The values are worked out here, once, before anything is put into
a command, so commands, list code and the command debugger all see plain
values; the text the person wrote stays in the project settings.

The order follows from the references; nobody has to number the constants.
Names that are no constant stay as they are (``$HOME`` belongs to the Shell).
So does a constant that names itself the way a Shell does, such as ``PATH``
= ``/opt/bin:$PATH``. List columns are not looked up: they differ per entry.
"""

from __future__ import annotations

import os
import re
from collections.abc import Collection, Mapping
from dataclasses import dataclass
from difflib import get_close_matches
from typing import Any

from core.command_values import PLACEHOLDER

# The folder of the open project; every project has it without defining it.
PROJECT_DIR = "project_dir"

# ``{project_dir}`` with the path written after it, up to where a path ends in
# a command. Only this piece is tidied, a constant may hold several words.
_PROJECT_PATH = re.compile(
    r"(?:\$\{project_dir\}|\{project_dir\}|\$project_dir\b)"
    r"(?P<rest>(?:[/\\][^\s\"';|&<>,:=()]*)?)"
)


def _name(match: re.Match[str]) -> str:
    return match.group("dollar_brace") or match.group("brace") or match.group("bare")


def _is_own_shell_name(match: re.Match[str], name: str) -> bool:
    return _name(match) == name and match.group("brace") is None


def references(name: str, value: Any, names: Mapping[str, Any]) -> tuple[str, ...]:
    """The constants that the text of constant ``name`` uses, in order."""

    if not isinstance(value, str):
        return ()
    found: dict[str, None] = {}
    for match in PLACEHOLDER.finditer(value):
        if _name(match) in names and not _is_own_shell_name(match, name):
            found[_name(match)] = None
    return tuple(found)


def find_circle(constants: Mapping[str, Any]) -> tuple[str, ...]:
    """The names of one circle, first name repeated at the end; empty if none."""

    finished: set[str] = set()
    for start in constants:
        path: list[str] = []
        # (name, references still to follow); no recursion, lists can be long.
        stack = [(start, iter(references(start, constants[start], constants)))]
        if start in finished:
            continue
        path.append(start)
        while stack:
            name, following = stack[-1]
            target = next(following, None)
            if target is None:
                finished.add(name)
                stack.pop()
                path.pop()
            elif target in path:
                return (*path[path.index(target):], target)
            elif target not in finished:
                path.append(target)
                stack.append((target, iter(references(target, constants[target], constants))))
    return ()


@dataclass(frozen=True)
class ConstantProblem:
    """A name in the text of a constant that was most likely meant otherwise."""

    # "unknown": no constant has the name; "column": a list column has it,
    # which differs per entry; "empty": the constant exists without a value.
    kind: str
    name: str


def constant_problems(
    name: str,
    constants: Mapping[str, Any],
    columns: Collection[str] = (),
    environment: Collection[str] = (),
) -> tuple[ConstantProblem, ...]:
    """Names in constant ``name`` that stay as they are or bring in nothing.

    ``{NAME}`` can only mean a constant. ``$NAME`` and ``${NAME}`` may also be
    a variable the Shell or the environment code of a module sets, so an
    unknown one counts only when it closely resembles an existing constant.
    """

    value = constants[name]
    if not isinstance(value, str):
        return ()
    found: dict[ConstantProblem, None] = {}
    for match in PLACEHOLDER.finditer(value):
        used = _name(match)
        if _is_own_shell_name(match, name) or used.isdigit():
            continue
        if used in constants:
            if isinstance(constants[used], str) and not constants[used].strip():
                found[ConstantProblem("empty", used)] = None
        elif used == PROJECT_DIR:
            continue
        elif used in columns:
            found[ConstantProblem("column", used)] = None
        elif match.group("brace") or (
            used not in environment
            and get_close_matches(
                used.lower(), [other.lower() for other in constants if other != name], 1, 0.8
            )
        ):
            found[ConstantProblem("unknown", used)] = None
    return tuple(found)


def constants_using(name: str, constants: Mapping[str, Any]) -> tuple[str, ...]:
    """The other constants whose text uses ``name``."""

    return tuple(
        other
        for other, value in constants.items()
        if other != name and name in references(other, value, constants)
    )


def rename_reference(value: Any, old: str, new: str) -> Any:
    """``value`` with every use of constant ``old`` spelled ``new``."""

    if not isinstance(value, str):
        return value

    def replace(match: re.Match[str]) -> str:
        if _name(match) != old:
            return match.group(0)
        if match.group("brace"):
            return "{" + new + "}"
        return "${" + new + "}" if match.group("dollar_brace") else "$" + new

    return PLACEHOLDER.sub(replace, value)


def resolve_constants(
    constants: Mapping[str, Any],
    project_dir: str | os.PathLike[str] | None,
) -> dict[str, Any]:
    """The values to use, ``project_dir`` included.

    A constant the project itself calls ``project_dir`` wins over the built-in
    one. Constants in a circle, which saving refuses, keep their text; the
    caller reports them (:func:`find_circle`). ``..`` in a path that starts
    with the project folder is worked out, so programs get a plain path.
    """

    builtin = project_dir is not None and PROJECT_DIR not in constants
    folder = os.path.abspath(os.fspath(project_dir)) if builtin else ""
    result: dict[str, Any] = {}

    def fill(name: str) -> Any:
        value = constants[name]
        if not isinstance(value, str):
            return value

        def replace(match: re.Match[str]) -> str:
            target = _name(match)
            if target in constants and not _is_own_shell_name(match, name):
                return str(result[target])
            return match.group(0)

        # Only the text of this constant is searched for names, never what
        # the folder or another constant brings in.
        pieces: list[str] = []
        position = 0
        for match in _PROJECT_PATH.finditer(value) if builtin else ():
            pieces.append(PLACEHOLDER.sub(replace, value[position : match.start()]))
            rest = PLACEHOLDER.sub(replace, match.group("rest"))
            path = os.path.normpath(folder + rest) if rest else folder
            if rest.endswith(("/", "\\")) and not path.endswith(os.sep):
                path += os.sep
            pieces.append(path)
            position = match.end()
        pieces.append(PLACEHOLDER.sub(replace, value[position:]))
        return "".join(pieces)

    waiting = dict(constants)
    while waiting:
        ready = [
            name
            for name in waiting
            if all(used in result for used in references(name, constants[name], constants))
        ]
        if not ready:
            # Only circles, and what is built on them, are left.
            result.update(waiting)
            break
        for name in ready:
            result[name] = fill(name)
            del waiting[name]
    ordered = {name: result[name] for name in constants}
    if builtin:
        ordered[PROJECT_DIR] = folder
    return ordered


__all__ = [
    "ConstantProblem",
    "PROJECT_DIR",
    "constant_problems",
    "constants_using",
    "find_circle",
    "references",
    "rename_reference",
    "resolve_constants",
]
