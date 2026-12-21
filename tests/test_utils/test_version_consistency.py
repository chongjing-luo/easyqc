"""The startup screen shows ``utils.__version__``; it must match easyqc.py."""

from __future__ import annotations

from pathlib import Path

import utils
from scripts.build_native_installer import read_product_version


PROJECT_ROOT = Path(__file__).resolve().parents[2]


def test_utils_version_matches_entrypoint_version_literal():
    assert utils.__version__ == read_product_version(PROJECT_ROOT)
