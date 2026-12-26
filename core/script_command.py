"""Commands that are a temporary script: a program, a language and the script.

The script is written to a temporary file and the program is started with it,
never through a Shell. A module stores such a command as text; the first line
says what runs the rest, and the editor shows the parts instead of that line:

    SCRIPT <program>            Python, also what EasyQC 1.4 reads
    SCRIPT:matlab <program>
    SCRIPT:r <program>

Python is run as ``program file.py``: the program may be ``python3`` or a viewer
that takes scripts, such as MRIcroGL. MATLAB and R end as soon as a script is
done and take their figures with them, so EasyQC has them wait until the figure
windows are closed. When the script fails they stop at once with the message.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass

PYTHON = "python"
MATLAB = "matlab"
R = "r"
LANGUAGES = (PYTHON, MATLAB, R)
NAMES = {PYTHON: "Python", MATLAB: "MATLAB", R: "R"}
SUFFIXES = {PYTHON: ".py", MATLAB: ".m", R: ".R"}
# The usual program of a language; Python scripts are mostly for a viewer.
DEFAULT_PROGRAMS = {PYTHON: "", MATLAB: "matlab", R: "Rscript"}
# Stands for the path of the temporary file in a preview.
SCRIPT_FILE = "<script file>"

_FIRST_LINE = re.compile(r"SCRIPT(?::(?P<language>matlab|r))?(?=\s|\Z)[^\S\n]*(?P<program>[^\n]*)")

# Rscript would otherwise draw into a file Rplots.pdf.
_R_DEVICES = {"Windows": "windows", "Darwin": "quartz"}
_R_AFTER = (
    "\n# Added by EasyQC: wait until the plot windows are closed.\n"
    'while (any(grepl("X11|quartz|windows", names(grDevices::dev.list())))) Sys.sleep(0.2)\n'
)


@dataclass(frozen=True)
class ScriptCommand:
    """One script command, as written or with its placeholders filled."""

    program: str
    body: str
    language: str = PYTHON

    def __post_init__(self) -> None:
        if self.language not in LANGUAGES:
            raise ValueError(f"unknown script language: {self.language!r}")

    @property
    def text(self) -> str:
        """The stored form; nothing at all when both parts are empty."""

        program = " ".join(self.program.splitlines()).strip()
        body = self.body.strip("\r\n").rstrip()
        if not program and not body:
            return ""
        keyword = "SCRIPT" if self.language == PYTHON else f"SCRIPT:{self.language}"
        return f"{keyword} {program}\n{body}"

    @property
    def description(self) -> str:
        """For records, which are in English: what runs this."""

        return f"{NAMES[self.language]} script run with {self.program}"

    def file_text(self, system: str) -> str:
        """What the temporary file holds on this ``platform.system()``."""

        if self.language == R:
            # In front of the first line, so that the lines keep their numbers.
            device = _R_DEVICES.get(system, "x11")
            return f'options(device = "{device}"); {self.body}{_R_AFTER}'
        return self.body if self.body.endswith("\n") else self.body + "\n"


def parse_script(text: str) -> ScriptCommand | None:
    """The parts of a stored script command; ``None`` for any other command."""

    stripped = str(text or "").strip()
    match = _FIRST_LINE.match(stripped)
    if match is None:
        return None
    return ScriptCommand(
        match["program"].strip(), stripped[match.end():][1:], match["language"] or PYTHON
    )


def script_arguments(
    language: str, program: Sequence[str], path: str, *, windows: bool = False
) -> list[str]:
    """The program and its arguments that run the script file ``path``."""

    if language != MATLAB:
        return [*program, path]
    octave = re.split(r"[\\/]", program[0])[-1].lower().startswith("octave")
    if octave:
        options = ["--quiet", "--eval"]
        # Otherwise closing it leaves a file "octave-workspace" behind.
        before = "sigterm_dumps_octave_core(false); "
        report = "fprintf(stderr,'%s\\n',easyqc_error.message)"
    else:
        # On Windows matlab.exe only starts MATLAB and ends, unless told to wait.
        # No -nosplash: newer versions (seen in R2026b) no longer know it and warn.
        options = [*(["-wait"] if windows else []), "-nodesktop", "-r"]
        before = ""
        report = "disp(getReport(easyqc_error,'extended','hyperlinks','off'))"
    quoted = path.replace("'", "''")
    return [
        *program,
        *options,
        f"{before}try, run('{quoted}'); catch easyqc_error, {report}; exit(1); end; "
        "while ~isempty(findall(0,'Type','figure','Visible','on')), pause(0.2); end; exit(0)",
    ]


__all__ = [
    "DEFAULT_PROGRAMS",
    "LANGUAGES",
    "MATLAB",
    "NAMES",
    "PYTHON",
    "R",
    "SCRIPT_FILE",
    "SUFFIXES",
    "ScriptCommand",
    "parse_script",
    "script_arguments",
]
