"""Pytest bootstrap ensuring repo root is importable."""

from __future__ import annotations

import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from tests._adk_test_stubs import install_stubs_if_missing  # noqa: E402

install_stubs_if_missing()
