"""Bring the database schema to the latest Alembic revision (run on API/worker start-up)."""
from __future__ import annotations

import logging
from pathlib import Path

from alembic import command
from alembic.config import Config

from .config import get_settings
from .db import normalize_url

log = logging.getLogger("practice_desk.migrate")
BACKEND_DIR = Path(__file__).resolve().parent.parent


def alembic_config(url: str | None = None) -> Config:
    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    cfg.set_main_option("sqlalchemy.url", normalize_url(url or get_settings().direct_url or get_settings().database_url).replace("%", "%%"))
    return cfg


def upgrade_db(url: str | None = None) -> None:
    command.upgrade(alembic_config(url), "head")
    log.info("database schema is at head")


if __name__ == "__main__":
    upgrade_db()
