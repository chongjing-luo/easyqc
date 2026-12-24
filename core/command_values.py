"""Put list values into a command so that they stay values.

A command template belongs to the person who wrote it; the QC list is data,
often from somebody else. Pasted as it is, a cell such as ``a; rm -rf x``
would be run by the Shell, and a harmless one such as ``T1 (1).nii.gz`` or
``it's.nii`` would break the command. The functions here follow the quotes of
the template and escape a list value for the place it lands in:

* :func:`fill_shell`: a command for ``sh`` or ``cmd.exe``;
* :func:`fill_direct`: a command EasyQC splits into arguments itself;
* :func:`fill_script`: the Python, MATLAB or R text of a script command.

Left alone on purpose:

* **Constants** (names outside ``data``) are written by the same people as
  the commands and may hold several words, options or ``$HOME``. Only inside a
  string of a script are they escaped too: ``"C:\\new"`` would otherwise mean
  a line break in Python and R.
* **The text of a script.** ``"{dir}\\anat"`` holds the character ``\\a`` in
  Python and R, not a folder. :func:`script_path_problems` finds such paths and
  :func:`with_forward_slashes` mends them; neither happens by itself, as ``\\n``
  may well be a line break. Only a backslash right before a placeholder is
  certainly a backslash, and is written as one.
* **Spaces and wildcards** in a list value. A column may hold several options
  or a pattern such as ``run-*.nii.gz``; quote the placeholder to keep a value
  with spaces together: ``"{path}"``.

``df$age`` in R and ``files{sub}`` in MATLAB are code, not placeholders. In
scripts of these languages only ``${name}`` is one outside a string; inside a
string every form is, and none in a comment.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Collection, Iterator, Mapping
from dataclasses import dataclass
from typing import Any

from core.script_command import MATLAB, PYTHON, R

PLACEHOLDER = re.compile(
    r"\$\{(?P<dollar_brace>\w+)\}"
    r"|\{(?P<brace>\w+)\}"
    r"|\$(?P<bare>\w+)"
)

PLAIN = "plain"
SINGLE = "single"
DOUBLE = "double"
ANSI = "ansi"  # bash's $'...'
COMMENT = "comment"
_BACKTICK = "backtick"
_PAREN = "paren"

_SHELL_SPECIAL = re.compile(r"[;&|<>()$`\"'\\]")
_DOUBLE_SPECIAL = re.compile(r"[$`\"\\]")
_WORD_START = re.compile(r"[\s;&|()]")
_HEREDOC = re.compile(r"<<(?P<dash>-?)[ \t]*(?P<quote>['\"\\]?)(?P<name>\w+)['\"]?")
_PLAIN_TOKEN = re.compile(r"[\w.+-]*\Z")
# Not 001, which is an identifier: as a number it would lose its zeros.
_NUMBER = re.compile(r"[+-]?(?:(?:0|[1-9]\d*)(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?\Z", re.ASCII)


def _name(match: re.Match[str]) -> str:
    return match.group("dollar_brace") or match.group("brace") or match.group("bare")


def _fill(
    template: str,
    variables: Mapping[str, Any],
    data: Collection[str],
    scanner: "_ShellScanner | _SplitScanner | _CmdScanner | _PythonScanner | _CodeScanner",
    escape: Callable[[str, bool], str],
    accept: Callable[[re.Match[str]], bool] = lambda _match: True,
) -> str:
    """Replace every known name once; ``escape`` sees where the scanner is.

    What ``accept`` refuses there is not a placeholder but part of the text.

    What ``escape`` returns unchanged is template text as far as the scanner
    is concerned (a constant with quotes of its own); the rest is one value.
    """

    result: list[str] = []
    position = 0
    for match in PLACEHOLDER.finditer(template):
        name = _name(match)
        if name not in variables:
            continue
        literal = template[position : match.start()]
        scanner.read(literal)
        result.append(literal)
        position = match.start()
        if not accept(match):
            continue
        value, is_data = str(variables[name]), name in data
        filled = escape(value, is_data)
        result.append(filled)
        if filled == value and not is_data:
            scanner.read(value)
        else:
            scanner.value_read()
        position = match.end()
    result.append(template[position:])
    return "".join(result)


# --- sh ---------------------------------------------------------------------


class _ShellScanner:
    """Where in the quoting of a POSIX shell command the text has got to."""

    def __init__(self) -> None:
        self.stack = [PLAIN]
        self.escaped = False  # a backslash waits for its character
        self.previous = "\n"
        self.heredocs: list[tuple[str, bool, bool]] = []
        self.heredoc: tuple[str, bool, bool] | None = None
        self.line = ""

    @property
    def context(self) -> str:
        top = self.stack[-1]
        return PLAIN if top in {_BACKTICK, _PAREN} else top

    def value_read(self) -> None:
        self.escaped = False
        self.previous = "x"
        self.line += "x"

    def read(self, text: str) -> None:
        index = 0
        while index < len(text):
            index = self._one(text, index)

    def _one(self, text: str, index: int) -> int:
        character = text[index]
        if self.heredoc is not None:
            if character != "\n":
                self.line += character
                return index + 1
            name, dash, _quoted = self.heredoc
            if (self.line.lstrip("\t") if dash else self.line) == name:
                self.heredoc = self.heredocs.pop(0) if self.heredocs else None
            self.line = ""
            self.previous = "\n"
            return index + 1
        if self.escaped:
            self.escaped = False
            self.previous = "x"
            return index + 1
        context = self.context
        if context == COMMENT:
            if character == "\n":
                self.stack.pop()
                self._line_end()
            return index + 1
        if context == SINGLE:
            if character == "'":
                self.stack.pop()
            self.previous = "x"
            return index + 1
        if context == ANSI:
            if character == "\\":
                self.escaped = True
            elif character == "'":
                self.stack.pop()
            self.previous = "x"
            return index + 1
        if character == "\\":
            self.escaped = True
            return index + 1
        if character == "`":
            if self.stack[-1] == _BACKTICK:
                self.stack.pop()
            elif _BACKTICK in self.stack:
                del self.stack[self.stack.index(_BACKTICK) :]
            else:
                self.stack.append(_BACKTICK)
            self.previous = "`"
            return index + 1
        if text.startswith("$(", index):
            self.stack.append(_PAREN)
            self.previous = "("
            return index + 2
        if context == DOUBLE:
            if character == '"':
                self.stack.pop()
            self.previous = "x"
            return index + 1
        # Plain text, also inside $( ) and backticks.
        if character == '"':
            self.stack.append(DOUBLE)
        elif text.startswith("$'", index):
            self.stack.append(ANSI)
            return index + 2
        elif character == "'":
            self.stack.append(SINGLE)
        elif character == "(":
            self.stack.append(_PAREN)
        elif character == ")" and self.stack[-1] == _PAREN:
            self.stack.pop()
        elif character == "#" and _WORD_START.match(self.previous):
            self.stack.append(COMMENT)
        elif character == "<" and not text.startswith("<<<", index):
            found = _HEREDOC.match(text, index)
            if found:
                self.heredocs.append(
                    (found["name"], bool(found["dash"]), bool(found["quote"]))
                )
                self.previous = "x"
                return found.end()
        elif text.startswith("<<<", index):
            self.previous = "<"
            return index + 3
        elif character == "\n":
            self._line_end()
        self.previous = character
        return index + 1

    def _line_end(self) -> None:
        self.previous = "\n"
        if self.heredocs:
            self.heredoc = self.heredocs.pop(0)
            self.line = ""


def _escape_sh(scanner: _ShellScanner, value: str) -> str:
    def backslash(match: re.Match[str]) -> str:
        return "\\" + match.group()

    if scanner.heredoc is not None:
        # Between <<END and END: only $, ` and \ mean anything, and with
        # <<'END' nothing does. A line of the value may look like the END.
        text = value.replace("\n", " ")
        return text if scanner.heredoc[2] else re.sub(r"[$`\\]", backslash, text)
    context = scanner.context
    if context == COMMENT:
        return value.replace("\n", " ")
    if context == SINGLE:
        return value.replace("'", "'\\''")
    if context == ANSI:
        return value.replace("\\", "\\\\").replace("'", "\\'")
    if context == DOUBLE:
        text = _DOUBLE_SPECIAL.sub(backslash, value)
    else:
        text = _SHELL_SPECIAL.sub(backslash, value).replace("\n", "'\n'")
        if text.startswith("#") and _WORD_START.match(scanner.previous):
            text = "\\" + text
    if scanner.escaped and text.startswith("\\"):
        text = text[1:]  # the template's own backslash escapes this one
    return text


# --- EasyQC's own splitting (shlex) ------------------------------------------


class _SplitScanner:
    """Where in the quoting of :func:`shlex.split` the text has got to."""

    def __init__(self) -> None:
        self.context = PLAIN
        self.escaped = False

    def value_read(self) -> None:
        self.escaped = False

    def read(self, text: str) -> None:
        for character in text:
            if self.escaped:
                self.escaped = False
            elif character == "\\" and self.context != SINGLE:
                self.escaped = True
            elif self.context == PLAIN:
                self.context = {"'": SINGLE, '"': DOUBLE}.get(character, PLAIN)
            elif character == ("'" if self.context == SINGLE else '"'):
                self.context = PLAIN


def _escape_split(scanner: _SplitScanner, value: str) -> str:
    if scanner.context == SINGLE:
        return value.replace("'", "'\\''")
    special = r"[\"\\]" if scanner.context == DOUBLE else r"[\"'\\]"
    text = re.sub(special, lambda match: "\\" + match.group(), value)
    return text[1:] if scanner.escaped and text.startswith("\\") else text


# --- cmd.exe ----------------------------------------------------------------


class _CmdScanner:
    """Whether a cmd.exe command is inside double quotes."""

    def __init__(self) -> None:
        self.quoted = False
        self.escaped = False

    def value_read(self) -> None:
        self.escaped = False

    def read(self, text: str) -> None:
        for character in text:
            if self.escaped:
                self.escaped = False
            elif character == '"':
                self.quoted = not self.quoted
            elif character == "^" and not self.quoted:
                self.escaped = True


def _escape_cmd(scanner: _CmdScanner, value: str) -> str:
    text = re.sub(r"[\r\n]+", " ", value)
    if scanner.quoted:
        return text.replace('"', '""')
    text = re.sub(r"[&|<>()^\"]", lambda match: "^" + match.group(), text)
    return text[1:] if scanner.escaped and text.startswith("^") else text


# --- Python -----------------------------------------------------------------


class _PythonScanner:
    """Whether Python text is inside a string literal or a comment, and which."""

    def __init__(self) -> None:
        self.quote = ""
        self.prefix = ""
        self.comment = False
        self.escaped = False
        self.word = ""

    def value_read(self) -> None:
        self.escaped = False
        self.word = ""

    def read(self, text: str) -> None:
        index = 0
        while index < len(text):
            character = text[index]
            if self.comment:
                self.comment = character != "\n"
                index += 1
            elif self.quote:
                if self.escaped:
                    self.escaped = False
                    index += 1
                elif character == "\\":
                    self.escaped = True
                    index += 1
                elif text.startswith(self.quote, index):
                    index += len(self.quote)
                    self.quote = ""
                    self.word = ""
                elif character == "\n" and len(self.quote) == 1:
                    self.quote = ""  # an unclosed string: the line is an error
                    index += 1
                else:
                    index += 1
            elif character == "#":
                self.comment = True
                index += 1
            elif character in "\"'":
                triple = character * 3
                self.quote = triple if text.startswith(triple, index) else character
                self.prefix = self.word.lower() if len(self.word) <= 2 else ""
                index += len(self.quote)
            else:
                self.word = self.word + character if character.isalnum() or character == "_" else ""
                index += 1


class ScriptValueError(ValueError):
    """A value that the place it is put in cannot hold."""


def _escape_python(scanner: _PythonScanner, value: str, is_data: bool) -> str:
    if scanner.comment:
        return re.sub(r"[\r\n]+", " ", value)
    if not scanner.quote:
        # Bare in the code: a number or a name stays as it is, other list
        # values become a string of their own.
        return value if not is_data or _PLAIN_TOKEN.match(value) else repr(value)
    quote = scanner.quote[0]
    if "r" in scanner.prefix:
        if quote in value or "\n" in value:
            raise ScriptValueError(
                f'值 {value} 里有引号或换行，不能放进 r"…" 字符串；请去掉引号前的 r'
            )
        text = value
    else:
        text = (
            value.replace("\\", "\\\\").replace(quote, "\\" + quote)
            .replace("\n", "\\n").replace("\r", "\\r")
        )
        if scanner.escaped:
            text = "\\" + text  # "D:\\{sub}": not \\001, but a backslash and 001
    return text.replace("{", "{{").replace("}", "}}") if "f" in scanner.prefix else text


# --- MATLAB and R -----------------------------------------------------------


class _CodeScanner:
    """Whether MATLAB or R text is inside a string or a comment."""

    def __init__(self) -> None:
        self.quote = ""  # what ends the string
        self.comment = False
        self.escaped = False

    def value_read(self) -> None:
        self.escaped = False

    def accepts(self, match: re.Match[str]) -> bool:
        if self.comment or self.quote == "`":
            return False
        return bool(self.quote) or match.group("dollar_brace") is not None


class _MatlabScanner(_CodeScanner):
    def __init__(self) -> None:
        super().__init__()
        self.previous = "\n"
        self.line = ""
        self.block = 0  # depth of %{ ... %} comments

    def value_read(self) -> None:
        self.previous = "x"
        self.line += "x"

    def read(self, text: str) -> None:
        index = 0
        while index < len(text):
            character = text[index]
            step = 1
            if character == "\n":
                # %{ and %} count when they are alone on their line.
                mark = self.line.strip()
                if mark == "%{":
                    self.block += 1
                elif mark == "%}" and self.block:
                    self.block -= 1
                self.line = ""
                self.quote = ""
                self.comment = self.block > 0
            else:
                self.line += character
                if self.comment:
                    pass
                elif self.quote:
                    if text.startswith(self.quote * 2, index):
                        self.line += character
                        step = 2
                    elif character == self.quote:
                        self.quote = ""
                elif character == "%" or text.startswith("...", index):
                    self.comment = True
                elif character == '"':
                    self.quote = character
                elif character == "'" and not re.match(r"[\w)\]}'.]", self.previous):
                    self.quote = character  # otherwise it transposes: x', (a+b)'
            self.previous = character
            index += step


class _RScanner(_CodeScanner):
    def __init__(self) -> None:
        super().__init__()
        self.word = ""
        self.raw = False

    def value_read(self) -> None:
        self.escaped = False
        self.word = ""

    def read(self, text: str) -> None:
        index = 0
        while index < len(text):
            character = text[index]
            step = 1
            if self.comment:
                self.comment = character != "\n"
            elif self.quote:
                if self.escaped:
                    self.escaped = False
                elif character == "\\" and not self.raw:
                    self.escaped = True
                elif text.startswith(self.quote, index):
                    step = len(self.quote)
                    self.quote = ""
                    self.raw = False
            elif character == "#":
                self.comment = True
            elif character in "\"'`":
                self.quote = character
                opening = (
                    re.compile(r"(-*)([(\[{])").match(text, index + 1)
                    if self.word in {"r", "R"} and character != "`" else None
                )
                if opening:  # r"(...)", R"---[...]---"
                    self.raw = True
                    self.quote = {"(": ")", "[": "]", "{": "}"}[opening[2]] + opening[1] + character
                    step += len(opening[0])
            self.word = (
                self.word + character
                if not self.quote and (character.isalnum() or character in "._") else ""
            )
            index += step


def _escape_matlab(scanner: _MatlabScanner, value: str, is_data: bool) -> str:
    if not scanner.quote and (not is_data or _NUMBER.match(value)):
        return value
    if "\n" in value or "\r" in value:
        raise ScriptValueError(f"值 {value} 里有换行，不能放进 MATLAB 的字符串")
    if scanner.quote:
        return value.replace(scanner.quote, scanner.quote * 2)
    return "'" + value.replace("'", "''") + "'"


def _escape_r(scanner: _RScanner, value: str, is_data: bool) -> str:
    if not scanner.quote and (not is_data or _NUMBER.match(value)):
        return value
    if scanner.raw:
        if scanner.quote in value:
            raise ScriptValueError(
                f'值 {value} 里有 {scanner.quote}，不能放进 r"(…)" 字符串；请用普通的引号'
            )
        return value
    quote = scanner.quote or '"'
    text = (
        value.replace("\\", "\\\\").replace(quote, "\\" + quote)
        .replace("\n", "\\n").replace("\r", "\\r")
    )
    if not scanner.quote:
        return f'"{text}"'
    return "\\" + text if scanner.escaped else text  # as in _escape_python


_CODE_LANGUAGES = {
    MATLAB: (_MatlabScanner, _escape_matlab),
    R: (_RScanner, _escape_r),
}


# --- Public -----------------------------------------------------------------


def fill_shell(
    template: str,
    variables: Mapping[str, Any],
    data: Collection[str],
    *,
    windows: bool = False,
) -> str:
    """A Shell command with its placeholders filled; ``data`` are list columns."""

    if windows:
        cmd = _CmdScanner()
        return _fill(
            template, variables, data, cmd,
            lambda value, is_data: _escape_cmd(cmd, value) if is_data else value,
        )
    shell = _ShellScanner()
    return _fill(
        template, variables, data, shell,
        lambda value, is_data: _escape_sh(shell, value) if is_data else value,
    )


def fill_direct(
    template: str,
    variables: Mapping[str, Any],
    data: Collection[str],
    *,
    windows: bool = False,
) -> str:
    """A command EasyQC splits itself: only quotes and backslashes matter.

    On Windows a backslash is an ordinary character of a path and a file name
    cannot hold a double quote, so there is nothing to escape.
    """

    scanner = _SplitScanner()
    return _fill(
        template, variables, data, scanner,
        lambda value, is_data: (
            _escape_split(scanner, value) if is_data and not windows else value
        ),
    )


def fill_script(
    template: str, variables: Mapping[str, Any], data: Collection[str],
    language: str = PYTHON,
) -> str:
    """The text of a script with its placeholders filled.

    Inside a string literal every value is escaped, constants as well.
    """

    if language in _CODE_LANGUAGES:
        make, escape = _CODE_LANGUAGES[language]
        code = make()
        return _fill(
            template, variables, data, code,
            lambda value, is_data: escape(code, value, is_data),
            code.accepts,
        )
    scanner = _PythonScanner()
    return _fill(
        template, variables, data, scanner,
        lambda value, is_data: _escape_python(scanner, value, is_data),
    )


@dataclass(frozen=True)
class ScriptPathProblem:
    """A folder or file name that the backslash before it turns into another text."""

    line: int
    written: str  # ``\\anat``


def script_path_problems(
    template: str, variables: Mapping[str, Any], language: str = PYTHON,
) -> list[ScriptPathProblem]:
    """The names in paths of a script that its language does not read as written."""

    return [
        ScriptPathProblem(
            template.count("\n", 0, position) + 1,
            re.compile(r"\\[\w.-]+").match(template, position)[0],
        )
        for position, broken in _path_backslashes(template, variables, language)
        if broken
    ]


def with_forward_slashes(
    template: str, variables: Mapping[str, Any], language: str = PYTHON,
) -> str:
    """The script with ``/`` in the paths :func:`script_path_problems` is about.

    Python, R and the viewers take ``/`` on Windows as well.
    """

    characters = list(template)
    for position, _broken in _path_backslashes(template, variables, language):
        characters[position] = "/"
    return "".join(characters)


def _path_backslashes(
    template: str, variables: Mapping[str, Any], language: str,
) -> Iterator[tuple[int, bool]]:
    """The single backslashes of every path with a broken name in it.

    Each with whether the name after it is broken. MATLAB reads a path in a
    string as it is written.
    """

    if language not in {PYTHON, R}:
        return
    # Python keeps a backslash before any other letter, R refuses it.
    escapes = r"[abfvnrtxuUN0-7]" if language == PYTHON else r"\w"
    broken = re.compile(rf"\\(?![nrt](?!\w)){escapes}")
    paths: dict[tuple[int, int], list[int]] = {}
    for position, start, end in _escaping_backslashes(template, language):
        paths.setdefault((start, end), []).append(position)
    for (start, end), positions in paths.items():
        if not _is_path(template[start:end], variables):
            continue
        found = [(position, bool(broken.match(template, position))) for position in positions]
        if any(is_broken for _position, is_broken in found):
            for position, is_broken in found:
                if is_broken or not re.compile(r"\\[nrt](?!\w)").match(template, position):
                    yield position, is_broken


def _escaping_backslashes(template: str, language: str) -> Iterator[tuple[int, int, int]]:
    """Every backslash in a string that is not doubled and not before a quote.

    With the start and the end of the string, or of its line in a longer one.
    """

    scanner = _PythonScanner() if language == PYTHON else _RScanner()
    position = 0
    for match in re.finditer(r"\\", template):
        scanner.read(template[position : match.start()])
        position = match.start()
        raw = "r" in scanner.prefix if isinstance(scanner, _PythonScanner) else scanner.raw
        if not scanner.quote or scanner.comment or scanner.escaped or raw:
            continue
        if template[position + 1 : position + 2] in {"\\", "'", '"', "\n", ""}:
            continue
        quote = scanner.quote[0]
        start = max(template.rfind(quote, 0, position), template.rfind("\n", 0, position)) + 1
        rest = re.compile(rf"(?:\\.|[^\\\n{quote}])*").match(template, position)
        yield position, start, rest.end()


def _is_path(text: str, variables: Mapping[str, Any]) -> bool:
    """Whether a string of a script looks like a path rather than a sentence."""

    filled = PLACEHOLDER.sub(lambda match: str(variables.get(_name(match), match[0])), text)
    return bool(
        re.match(r"[A-Za-z]:[\\/]|[\\/~]", filled)
        or re.search(r"\\[abfv]\w|\\\$?\{\w+\}|\.[A-Za-z]\w{1,3}$", text)
    )


def script_names(template: str, language: str = PYTHON) -> set[str]:
    """The names a script uses as placeholders, known or not."""

    matches = list(PLACEHOLDER.finditer(template))
    if language not in _CODE_LANGUAGES:
        return {_name(match) for match in matches}
    scanner = _CODE_LANGUAGES[language][0]()
    names: set[str] = set()
    position = 0
    for match in matches:
        scanner.read(template[position : match.start()])
        position = match.start()
        if scanner.accepts(match):
            names.add(_name(match))
            scanner.value_read()
            position = match.end()
    return names


__all__ = [
    "PLACEHOLDER",
    "ScriptPathProblem",
    "ScriptValueError",
    "fill_direct",
    "fill_script",
    "fill_shell",
    "script_names",
    "script_path_problems",
    "with_forward_slashes",
]
