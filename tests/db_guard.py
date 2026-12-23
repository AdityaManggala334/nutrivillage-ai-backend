"""Guard isolasi database test (Stage 5B.3.21).

Menolak create_all/drop_all pada database aktif atau database non-test.
Hanya SQLite di direktori temp yang diizinkan.
"""
from __future__ import annotations

import tempfile
from pathlib import Path

from sqlalchemy import MetaData
from sqlalchemy.engine import make_url

ACTIVE_DB = (Path.home() / ".nutrivillage" / "nv_demo.db").resolve()
_ACTIVE_DIR = (Path.home() / ".nutrivillage").resolve()
_ALLOWED_ROOTS = tuple({Path(tempfile.gettempdir()).resolve(), Path("/tmp").resolve(), Path("/var/tmp").resolve()})
_ORIG_CREATE_ALL = MetaData.create_all
_ORIG_DROP_ALL = MetaData.drop_all


def safe_url_text(url) -> str:
    try:
        return make_url(str(url)).render_as_string(hide_password=True)
    except Exception:
        return "sqlite:///..." if "sqlite" in str(url) else "<url tidak valid>"


def is_safe_test_url(url) -> bool:
    try:
        text = str(url)
        if text in ("sqlite://", "sqlite:///:memory:"):
            return True
        if not text.startswith("sqlite:///"):
            return False
        raw = text[len("sqlite:///"):].split("?", 1)[0]
        if not raw:
            return False
        path = Path(raw).resolve()
        if path == ACTIVE_DB:
            return False
        try:
            path.relative_to(_ACTIVE_DIR)
            return False
        except ValueError:
            pass
        return any(path == root or root in path.parents for root in _ALLOWED_ROOTS)
    except Exception:
        return False


def assert_safe_test_database_url(url) -> None:
    if not is_safe_test_url(url):
        raise RuntimeError(
            "Operasi destructive/create schema ditolak: database test harus SQLite temp, "
            f"bukan database aktif (target: {safe_url_text(url)})."
        )


def _bind_url(bind):
    if hasattr(bind, "engine"):
        bind = bind.engine
    return getattr(bind, "url", bind)


def install_guard() -> None:
    if getattr(MetaData, "_nv_test_guard", False):
        return

    def guarded_create_all(self, bind, *args, **kwargs):
        assert_safe_test_database_url(_bind_url(bind))
        return _ORIG_CREATE_ALL(self, bind, *args, **kwargs)

    def guarded_drop_all(self, bind, *args, **kwargs):
        assert_safe_test_database_url(_bind_url(bind))
        return _ORIG_DROP_ALL(self, bind, *args, **kwargs)

    MetaData.create_all = guarded_create_all
    MetaData.drop_all = guarded_drop_all
    MetaData._nv_test_guard = True
