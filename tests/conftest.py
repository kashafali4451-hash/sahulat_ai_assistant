"""Shared pytest fixtures creating an isolated seeded SQLite database."""

from __future__ import annotations

from pathlib import Path
import pytest

from database.db import init_db


@pytest.fixture()
def seeded_db(tmp_path: Path) -> Path:
    """Create and seed an isolated SQLite DB per test."""
    db_file = tmp_path / "test_sahulat.db"
    init_db(db_path=db_file)
    return db_file
