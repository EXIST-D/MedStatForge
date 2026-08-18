"""Alembic bootstrap used by API startup and explicit operations commands."""

from __future__ import annotations

import os
from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import text

from app.database import engine


_MIGRATION_LOCK = 2026081801


def _config() -> Config:
    root = Path(__file__).resolve().parents[1]
    config = Config(str(root / "alembic.ini"))
    config.set_main_option("script_location", str(root / "migrations"))
    config.set_main_option("sqlalchemy.url", os.getenv("DATABASE_URL", "sqlite:////tmp/medstatforge.db"))
    return config


def upgrade_database(revision: str = "head") -> None:
    """Apply forward-only migrations once, coordinating concurrent API starts."""
    config = _config()
    if engine.dialect.name != "postgresql":
        command.upgrade(config, revision)
        return
    # Run Alembic through the same connection which owns the transaction-level
    # advisory lock. Holding a lock on a separate SQLAlchemy connection would
    # not coordinate the actual migration statements.
    with engine.begin() as connection:
        connection.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": _MIGRATION_LOCK})
        config.attributes["connection"] = connection
        command.upgrade(config, revision)
