#!/usr/bin/env python3
"""Put the results of several computers side by side.

    python release_test/compare.py RESULTS... --output comparison.md

Each RESULTS is a file EasyQC-<version>-results-<system>.zip that a tester sent
back, or the unpacked folder results_<system>. The tables go into the audit of
the release, into the supplement of the article and into section 6.13 of the
documentation. Nothing is judged here: a step counts as passed only if its own
computer said so, and what a computer did not test stays empty.
"""

import argparse
import csv
import io
import json
import re
import sys
import zipfile
from pathlib import Path, PurePosixPath

VERDICT = "result (pass/fail)"
NAMES = {"linux": "Linux", "mac": "macOS", "windows": "Windows"}
# Moments differ on every computer; everything else in the exported table must not.
TIME = re.compile(r"\d{4}-\d\d-\d\d[ T]\d\d:\d\d:\d\d")


class Results:
    """What one computer sent back."""

    def __init__(self, source: Path) -> None:
        if source.is_dir():
            self._read = lambda name: (source / name).read_bytes()
            names = [path.relative_to(source).as_posix() for path in source.rglob("*") if path.is_file()]
        else:
            packed = zipfile.ZipFile(source)
            tops = {PurePosixPath(name).parts[0] for name in packed.namelist()}
            if len(tops) != 1:
                raise SystemExit(f"{source}: expected one folder results_<system> inside, found {sorted(tops)}")
            top = tops.pop()
            self._read = lambda name: packed.read(f"{top}/{name}")
            names = [name[len(top) + 1:] for name in packed.namelist()]
        if "results.json" not in names:
            raise SystemExit(f"{source}: there is no results.json inside")
        self.data = json.loads(self._read("results.json"))
        system = str(self.data["computer"].get("system") or "")
        self.system = next((key for key, word in (("mac", "macOS"), ("windows", "Windows")) if word in system), "linux")
        self.name = NAMES[self.system]
        self.judged = self._table("judgement.csv") if "judgement.csv" in names else []
        self.exported = self._table("exported/case_results.csv") if "exported/case_results.csv" in names else None

    def _table(self, name: str) -> list[dict]:
        return list(csv.DictReader(io.StringIO(self._read(name).decode("utf-8-sig"))))

    def viewers(self) -> dict[str, dict]:
        return {**self.data.get("case", {}), **self.data.get("viewers", {})}

    def times(self, module: str) -> str:
        """Seconds until the picture stood still: first item / second item."""

        one = self.viewers().get(module)
        if not one:
            return ""
        shown = ["–" if run["ready"] is None else f"{run['ready']:.1f}" for run in one["runs"][:2]]
        return " / ".join(shown)

    def picture(self, module: str) -> str:
        one = self.viewers().get(module)
        pictures = {name for run in one["runs"] for name in run["pictures"]} if one else set()
        found = {(row[VERDICT].strip() or "not judged") for row in self.judged if row["picture"] in pictures}
        return ", ".join(sorted(found))


def table(head: list[str], rows: list[list[str]]) -> list[str]:
    lines = ["| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
    return lines + ["| " + " | ".join(" ".join(str(cell).replace("|", "/").split()) for cell in row) + " |" for row in rows]


def same_export(first: Results, other: Results) -> str:
    """Whether two computers exported the same table, apart from the moments."""

    if first.exported is None or other.exported is None:
        return "no exported table"
    plain = lambda rows: [{key: TIME.sub("<time>", value or "") for key, value in row.items()} for row in rows]  # noqa: E731
    return "the same" if plain(first.exported) == plain(other.exported) else "DIFFERENT"


def report(all_results: list[Results]) -> str:
    names = [one.name for one in all_results]
    lines = ["# EasyQC on several computers", "", "## Computers", ""]
    facts = [
        ("EasyQC", lambda d: f"{d['easyqc']} ({'packaged program' if d.get('released_package') else 'source'})"),
        ("Date", lambda d: d["date"]),
        ("System", lambda d: d["computer"].get("system") or ""),
        ("Processor", lambda d: d["computer"].get("processor") or ""),
        ("Memory (GB)", lambda d: d["computer"].get("memory_gb") or ""),
        ("Graphics", lambda d: d["computer"].get("graphics") or ""),
        ("First start / median of the others (s)", lambda d: _starts(d.get("start_seconds"))),
        ("Steps passed", lambda d: f"{sum(s['result'] == 'pass' for s in d['steps'].values())} of {len(d['steps'])}"),
    ]
    lines += table(["", *names], [[label, *(fact(one.data) for one in all_results)] for label, fact in facts])
    programs = list(dict.fromkeys(name for one in all_results for name in one.data["programs"]))
    lines += ["", "## Versions of the viewers", ""]
    lines += table(["Program", *names], [[name, *(_version(one.data["programs"].get(name)) for one in all_results)] for name in programs])
    lines += ["", "## Steps in EasyQC", ""]
    steps = {key: step for one in all_results for key, step in one.data["steps"].items() if not key.startswith("V_")}
    lines += table(["Step", "What", *names], [
        [key, step["title"], *(one.data["steps"].get(key, {}).get("result", "") for one in all_results)] for key, step in steps.items()])
    lines += ["", "## Viewers", "", "Seconds until the picture stood still, first / second item; then the verdict on the pictures.", ""]
    modules = list(dict.fromkeys(name for one in all_results for name in one.viewers()))
    lines += table(["Module", *(f"{name}, {what}" for name in names for what in ("s", "picture"))], [
        [module, *(cell for one in all_results for cell in (one.times(module), one.picture(module)))] for module in modules])
    lines += ["", "## Exported table of the example", ""]
    lines += [f"- {other.name} and {all_results[0].name}: {same_export(all_results[0], other)}" for other in all_results[1:]]
    lines += ["", "## What did not pass", ""]
    for one in all_results:
        failed = [f"- {one.name}, {step['id']}: {step.get('error', '')[:200]}" for step in one.data["steps"].values() if step["result"] != "pass"]
        reasons: dict[str, list[str]] = {}
        for row in one.judged:
            if row[VERDICT].strip() == "fail":
                reasons.setdefault(row["remark"][:300], []).append(row["picture"].removesuffix(".png"))
        failed += [f"- {one.name}, pictures {', '.join(names)}: {why}" for why, names in reasons.items()]
        lines += failed or [f"- {one.name}: nothing"]
    return "\n".join(lines) + "\n"


def _starts(seconds: list[float] | None) -> str:
    if not seconds:
        return ""
    others = sorted(seconds[1:]) or seconds
    middle = len(others) // 2
    median = others[middle] if len(others) % 2 else (others[middle - 1] + others[middle]) / 2
    return f"{seconds[0]:.2f} / {median:.2f}"


def _version(entry: dict | None) -> str:
    if not entry or not entry.get("path"):
        return "not tested"
    return entry.get("version") or "tested, version not recorded"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("results", nargs="+", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    given = parser.parse_args()
    all_results = [Results(source) for source in given.results]
    versions = {one.data["easyqc"] for one in all_results}
    if len(versions) > 1:
        print("NOTE: the computers tested different versions:", ", ".join(sorted(versions)), file=sys.stderr)
    given.output.write_text(report(all_results), encoding="utf-8")
    print(given.output)
    return 0


if __name__ == "__main__":
    sys.exit(main())
