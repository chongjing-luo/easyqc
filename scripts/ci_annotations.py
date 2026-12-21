"""Write why a failing workflow step failed into GitHub annotations.

Runs in the installer workflow (``.github/workflows/native-installers.yml``),
whose steps keep their output in a log.  The job log can only be read by a
signed-in reader with admin rights; the annotations of a public repository can
be read by anyone.  A step shows ten error annotations and drops the rest
(observed, not documented: runs 8 and 9 showed the first ten of the fifteen
lines the contract-test step wrote).  So the lines that say why are packed
whole into as few annotations as possible, and when even that is too much the
last one says how many more are in the log only.

    python scripts/ci_annotations.py --log "$RUNNER_TEMP/freeze.log" \\
        --title "Freeze failed" --what "log lines" --tail 60
    python scripts/ci_annotations.py --log "$RUNNER_TEMP/contract-tests.log" \\
        --title "Contract test failed" --what "failed tests" --failed-tests \\
        --otherwise-title "Contract tests did not run" --tail 12
    python scripts/ci_annotations.py --title "Windows setup failed" --tail 60 \\
        --line "$exception" --log "$log"

The ``::error`` commands go to stdout as UTF-8.  The status is 0, or 1 when
the log cannot be read: the step then still fails with the exit code of its
own command, which is the one that matters.
"""

from __future__ import annotations

import argparse
from collections.abc import Sequence
from pathlib import Path
import re
import sys

# One annotation holds a few thousand characters; this leaves room for the
# runner's own framing and for the header and footer below.
MESSAGE_CHARS = 3000
MAX_ANNOTATIONS = 10
JOINED = "%0A"  # how a workflow command writes a line break inside its message

ANSI_COLOUR = re.compile("\x1b\\[[0-9;]*m")
# pytest's short summary, switched on by ``-ra``, names every failing test.
FAILED_TEST = re.compile(r"^(FAILED|ERROR) ")


def _escaped(line: str) -> str:
    return line.replace("%", "%25").replace("\r", "")


def _cut(line: str, limit: int) -> str:
    """``line`` shortened until its escaped form fits ``limit`` characters."""

    while len(_escaped(line)) > limit:
        line = line[: len(line) // 2] + "…"
    return line


def _annotation(title: str, lines: Sequence[str]) -> str:
    return f"::error title={title}::" + JOINED.join(_escaped(line) for line in lines)


def _batch(lines: Sequence[str], limit: int) -> list[list[str]]:
    """``lines`` grouped, in order, into batches that each fit ``limit`` characters."""

    batches: list[list[str]] = []
    current: list[str] = []
    used = 0
    for line in lines:
        size = len(_escaped(line)) + len(JOINED)
        if current and used + size > limit:
            batches.append(current)
            current, used = [], 0
        current.append(line)
        used += size
    if current:
        batches.append(current)
    return batches


def report(
    lines: Sequence[str],
    *,
    title: str,
    what: str = "log lines",
    message_chars: int = MESSAGE_CHARS,
    max_annotations: int = MAX_ANNOTATIONS,
) -> list[str]:
    """The ``::error`` commands that show ``lines``: the first starts with how
    many there are; when some do not fit, the last ends with how many are left
    out.  Nothing for no lines."""

    if "," in title:
        raise ValueError(f"an annotation title cannot hold a comma: {title!r}")
    if not lines:
        return []
    header = f"{len(lines)} {what}"
    footer_room = 80
    batches = _batch(
        (_cut(line, message_chars) for line in lines),
        message_chars - len(header) - len(JOINED) - footer_room,
    )
    kept, left_out = batches[:max_annotations], batches[max_annotations:]
    annotations = [[header, *kept[0]], *kept[1:]]
    if left_out:
        annotations[-1] = [
            *annotations[-1],
            f"[{sum(len(batch) for batch in left_out)} more {what} are in the job log only]",
        ]
    return [_annotation(title, batch) for batch in annotations]


def read_log(path: Path) -> list[str]:
    """The non-empty lines of a step's log, without terminal colour codes."""

    text = path.read_bytes().decode("utf-8-sig", "replace")
    return [
        line for line in (ANSI_COLOUR.sub("", line) for line in text.splitlines())
        if line.strip()
    ]


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Write the lines that say why a workflow step failed as GitHub annotations"
    )
    parser.add_argument("--log", type=Path, help="the step's output")
    parser.add_argument(
        "--line", action="append", default=[], help="a line to show first; may be repeated"
    )
    parser.add_argument("--title", required=True, help="annotation title; no comma")
    parser.add_argument("--what", default="log lines", help="what the lines are, plural")
    parser.add_argument(
        "--tail", type=int, default=40, help="how many of the log's last lines to show"
    )
    parser.add_argument(
        "--failed-tests",
        action="store_true",
        help="show pytest's FAILED/ERROR summary lines; the tail when there is none",
    )
    parser.add_argument(
        "--otherwise-title",
        help="the title for the tail, when --failed-tests finds no failed test",
    )
    args = parser.parse_args(argv)
    if args.log is None and not args.line:
        parser.error("--log or --line is required")

    try:
        log = read_log(args.log) if args.log is not None else []
    except OSError as exc:
        print(f"ci_annotations: cannot read {args.log}: {exc}", file=sys.stderr)
        return 1
    tail = [*args.line, *log[-args.tail :]]
    if not args.failed_tests:
        annotations = report(tail, title=args.title, what=args.what)
    else:
        failed = [line for line in log if FAILED_TEST.match(line)]
        annotations = (
            report([*args.line, *failed], title=args.title, what=args.what)
            if failed
            else report(tail, title=args.otherwise_title or args.title)
        )
    for annotation in annotations:
        sys.stdout.buffer.write(annotation.encode("utf-8") + b"\n")
    sys.stdout.flush()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
