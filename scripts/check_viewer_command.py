"""Check how one viewer command behaves when EasyQC starts it.

Input: one command line, exactly as it would be written in a module (after
the placeholders are filled in), and whether it runs directly or through the
system Shell. Output: a short report and a JSON summary of what EasyQC sees:

* whether the command failed at once (and its exit code and error output);
* whether it was still running after ``--seconds``;
* whether EasyQC could close it, as it does before opening the next item when
  "close the viewers EasyQC started" is on.

It starts the command through EasyQC's own ``CodeExecutor``, so the result is
the same as during QC. Nothing is written to any project. Examples (macOS)::

    python scripts/check_viewer_command.py \\
        "/Applications/MRIcroGL.app/Contents/MacOS/MRIcroGL /no/such/file.nii.gz"
    python scripts/check_viewer_command.py --shell \\
        "open -a MRIcroGL /data/sub-01/anat/T1w.nii.gz"

Watch the viewer's window while it runs: the script can only tell whether the
*program EasyQC started* ended, not whether a window is still on screen (for
``open -a`` the window belongs to another process). ``--ask`` asks you at the
end and records your answer in the summary.
"""

from __future__ import annotations

import argparse
import json
import platform
import sys
import time
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from core.code_executor import (  # noqa: E402
    CodeExecutor,
    CodeExecutorError,
    is_multicmd,
    viewer_startup_window,
)


def _english(text: str) -> str:
    """EasyQC's own messages are written in Chinese; report them in English."""

    try:
        from PySide6.QtCore import QSettings

        from gui_qt.i18n import LanguageController

        return LanguageController(settings=QSettings(), language="en").translate_source(
            text
        )
    except Exception:
        return text


def _output_lines(executor: CodeExecutor) -> list[str]:
    try:
        batch = executor.command_output_since(0)
    except Exception:
        return []
    return [
        f"{event.kind}: {_english(event.text) if event.kind == 'warning' else event.text}".rstrip()
        for event in batch.events
        if event.kind in {"stdout", "stderr", "exit", "warning"} and event.text
    ]


def check_command(
    command: str,
    *,
    shell: bool,
    seconds: float,
    close: bool = True,
) -> dict:
    """Start ``command`` as EasyQC does and report what happened."""

    executor = CodeExecutor()
    result: dict = {
        "command": command,
        "mode": "shell" if shell else "direct",
        "system": f"{platform.system()} {platform.release()} ({platform.machine()})",
        "startup_window_seconds": viewer_startup_window(),
    }
    try:
        try:
            # The MULTICMD form is several commands, split as EasyQC splits it.
            commands = (
                executor.render_command_plan(command, {}, shell=shell)[1]
                if is_multicmd(command)
                else {0: command}
            )
            processes = executor.start_commands(commands, shell=shell)
        except CodeExecutorError as exc:
            result.update(status="failed_at_start", error=_english(str(exc)))
            result["output"] = _output_lines(executor)
            return result

        deadline = time.monotonic() + max(0.0, seconds)
        while time.monotonic() < deadline and any(item.poll() is None for item in processes):
            time.sleep(0.1)
        # Of several commands, one that failed is reported before one that runs.
        codes = [item.poll() for item in processes]
        returncode = next((code for code in codes if code), None if None in codes else 0)
        tracked = executor.running_commands()
        if returncode is None:
            result["status"] = "running"
        elif returncode == 0 and tracked:
            # A Shell launcher that put the viewer in the background.
            result["status"] = "launcher_exited_viewer_running"
        elif returncode == 0:
            result["status"] = "exited"
        else:
            result["status"] = "failed_later"
        result["exit_code"] = returncode
        result["seconds_watched"] = seconds
        result["tracked_after_wait"] = len(tracked)
        if close:
            executor.close_current_processes(timeout=5)
            result["closed_by_easyqc"] = (
                all(item.poll() is not None for item in processes) and not executor.current_processes
            )
        result["output"] = _output_lines(executor)
        return result
    finally:
        try:
            executor.close()
        except Exception:
            pass


_EXPLANATIONS = {
    "failed_at_start": (
        "The command ended with an error within the startup window; EasyQC "
        "shows this error in the QC window and its command output."
    ),
    "running": (
        "The program was still running; EasyQC treats it as the viewer and "
        "can close it before the next item."
    ),
    "launcher_exited_viewer_running": (
        "The Shell exited but the program it put in the background is still "
        "tracked; EasyQC closes it together with the Shell's process group."
    ),
    "exited": (
        "The command ended without an error. If a viewer window is still "
        "open, it belongs to another process (for example after `open -a`), "
        "and EasyQC cannot close it."
    ),
    "failed_later": (
        "The command ended with an error after the startup window; EasyQC "
        "marks the command status in red and keeps its output."
    ),
}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Check how one viewer command behaves when EasyQC starts it."
    )
    parser.add_argument("command", help="the command line, placeholders filled in")
    parser.add_argument(
        "--shell",
        action="store_true",
        help="run through the system Shell (the module's “Shell” mode)",
    )
    parser.add_argument(
        "--seconds",
        type=float,
        default=5.0,
        help="how long to watch the program before closing it (default 5)",
    )
    parser.add_argument(
        "--keep-open",
        action="store_true",
        help="do not close the program at the end",
    )
    parser.add_argument(
        "--ask",
        action="store_true",
        help="ask whether the viewer window closed, and record the answer",
    )
    parser.add_argument("--json", type=Path, help="also write the summary here")
    args = parser.parse_args(argv)

    result = check_command(
        args.command,
        shell=args.shell,
        seconds=args.seconds,
        close=not args.keep_open,
    )
    if args.ask and not args.keep_open and result["status"] != "failed_at_start":
        answer = input("Did the viewer window close? [y/n] ").strip().lower()
        result["window_closed_observed"] = answer.startswith("y")

    print(f"Command : {result['command']}")
    print(f"Mode    : {result['mode']}    System: {result['system']}")
    print(f"Status  : {result['status']}")
    print(f"          {_EXPLANATIONS[result['status']]}")
    if "error" in result:
        print(f"Error   : {result['error']}")
    if "exit_code" in result:
        print(f"Exit    : {result['exit_code']}")
    if "closed_by_easyqc" in result:
        print(f"Closed by EasyQC: {result['closed_by_easyqc']}")
    if "window_closed_observed" in result:
        print(f"Window closed (observed): {result['window_closed_observed']}")
    for line in result.get("output", [])[-20:]:
        print(f"  | {line}")
    summary = json.dumps(result, ensure_ascii=False, indent=2)
    print(summary)
    if args.json is not None:
        args.json.write_text(summary + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
