import os
from uuid import uuid4

import psycopg
import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import make_url

from backend.app.preferences import database


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture
def isolated_rounds(monkeypatch):
    dsn = os.getenv("TEST_DATABASE_URL")
    if not dsn:
        pytest.skip("Requires a disposable PostgreSQL server")
    schema = "exchange_" + uuid4().hex
    url = make_url(dsn).set(drivername="postgresql+psycopg").update_query_dict(
        {"options": f"-csearch_path={schema}"}
    )
    monkeypatch.setenv("DATABASE_URL", url.render_as_string(hide_password=False))
    monkeypatch.setenv("ORGANIZER_SUBJECTS", "club")
    database.cache_clear()
    with psycopg.connect(dsn, autocommit=True) as admin:
        admin.execute(f"CREATE SCHEMA {schema}")
        try:
            command.upgrade(Config("alembic.ini"), "head")
            yield database()
        finally:
            database().dispose()
            database.cache_clear()
            admin.execute(f"DROP SCHEMA {schema} CASCADE")
