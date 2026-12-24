"""Shell commands on Windows: a batch file.

``cmd.exe /c TEXT`` is not how several lines run on Windows: it reads the first
one only, and has no way to write a ``%`` that is not a variable. Written to a
batch file, the text means what it means in any ``.bat``: line after line, ``^``
at the end of a line that goes on, ``%%`` for one ``%``.
"""

from __future__ import annotations

import subprocess
import tempfile
from pathlib import Path

# Its own console, without a window: the code page below is that console's.
CREATION_FLAGS = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0) | getattr(
    subprocess, "CREATE_NO_WINDOW", 0
)


def write_batch_file(text: str) -> tuple[str, Path]:
    """The command (for ``shell=True``) that runs ``text``, and its file.

    cmd.exe reads the file while it runs, so delete it only afterwards.
    """

    lines = ["@echo off", *text.splitlines(), ""]
    with tempfile.NamedTemporaryFile(
        mode="wb", suffix=".bat", prefix="easyqc_command_", delete=False,
    ) as handle:
        handle.write("\r\n".join(lines).encode("utf-8"))
        path = Path(handle.name)
    # The file is UTF-8, so the console has to read UTF-8 before it opens it.
    return f'"%SystemRoot%\\System32\\chcp.com" 65001 > nul & "{path}"', path


__all__ = ["CREATION_FLAGS", "write_batch_file"]
