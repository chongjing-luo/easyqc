#!/usr/bin/env python3
"""Make the test kit of a release: what a computer needs to test this version.

    python release_test/build_kit.py --output-dir DIR [--source-revision COMMIT]

EasyQC-<version>-test-kit.zip is unpacked into the ISYB folder, next to BIDS.
It holds the folder kit/ and says which version and commit it belongs to.
SHA256SUMS goes with it.
"""

import argparse
import hashlib
import json
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from utils import __version__ as VERSION  # noqa: E402


def build(output: Path, revision: str) -> Path:
    """Pack the kit; the same content gives the same file."""

    kit = ROOT / "release_test/kit"
    inside = {path.relative_to(kit).as_posix(): path.read_bytes() for path in kit.rglob("*")
              if path.is_file() and "__pycache__" not in path.parts}
    inside["kit.json"] = json.dumps({"version": VERSION, "source_revision": revision}, indent=4).encode() + b"\n"
    output.mkdir(parents=True, exist_ok=True)
    target = output / f"EasyQC-{VERSION}-test-kit.zip"
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as packed:
        for name, content in sorted(inside.items()):
            entry = zipfile.ZipInfo(f"easyqc_test_{VERSION}/{name}", (2020, 1, 1, 0, 0, 0))
            entry.external_attr = 0o100644 << 16
            entry.compress_type = zipfile.ZIP_DEFLATED
            packed.writestr(entry, content)
    digest = hashlib.sha256(target.read_bytes()).hexdigest()
    (output / "SHA256SUMS").write_text(f"{digest}  {target.name}\n", encoding="utf-8")
    return target


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--source-revision", default="", help="the commit this is built from")
    given = parser.parse_args()
    made = build(given.output_dir, given.source_revision)
    print(made, made.stat().st_size)
