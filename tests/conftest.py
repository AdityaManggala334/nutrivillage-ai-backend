"""Isolasi database test: jangan pernah menyentuh database development aktif."""

from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from db_guard import install_guard  # noqa: E402

_TEST_DIR = Path(tempfile.mkdtemp(prefix="nv_test_5b321_"))
os.environ["DATABASE_URL"] = f"sqlite:///{_TEST_DIR / 'test.db'}"
os.environ["ENVIRONMENT"] = "development"
os.environ["SEED_DEMO_ACCOUNTS"] = "0"
os.environ["RESET_DATA"] = "0"

install_guard()
