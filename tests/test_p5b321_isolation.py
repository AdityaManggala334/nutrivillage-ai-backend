"""Bukti guard isolasi database test (Stage 5B.3.21)."""

from __future__ import annotations

import os

import pytest
from sqlalchemy import Column, Integer, MetaData, Table, create_engine

from db_guard import (
    ACTIVE_DB,
    assert_safe_test_database_url,
    is_safe_test_url,
    safe_url_text,
)


def test_url_database_aktif_ditolak():
    active = f"sqlite:///{ACTIVE_DB}"
    assert not is_safe_test_url(active)
    with pytest.raises(RuntimeError, match="database aktif"):
        assert_safe_test_database_url(active)


@pytest.mark.parametrize(
    "url",
    [
        "mysql+pymysql://user:pass@localhost/nutri",
        "postgresql://user:pass@localhost/nutri",
        "sqlite:///relative.db",
        f"sqlite:///{ACTIVE_DB}",
    ],
)
def test_url_non_test_ditolak(url):
    assert not is_safe_test_url(url)
    with pytest.raises(RuntimeError):
        assert_safe_test_database_url(url)


def test_url_temp_dan_memory_diizinkan(tmp_path):
    assert is_safe_test_url("sqlite://")
    assert is_safe_test_url("sqlite:///:memory:")
    assert is_safe_test_url(f"sqlite:///{tmp_path / 'x.db'}")


def test_drop_all_dan_create_all_tidak_dapat_menarget_database_aktif():
    md = MetaData()
    Table("uji", md, Column("id", Integer, primary_key=True))
    engine = create_engine(f"sqlite:///{ACTIVE_DB}")
    with pytest.raises(RuntimeError, match="database aktif"):
        md.drop_all(bind=engine)
    with pytest.raises(RuntimeError, match="database aktif"):
        md.create_all(bind=engine)


def test_environment_dan_engine_test_menggunakan_database_temp():
    url = os.environ["DATABASE_URL"]
    assert is_safe_test_url(url)
    assert str(ACTIVE_DB) not in url
    assert safe_url_text(url).startswith("sqlite:///")
    assert "password" not in safe_url_text(url)
