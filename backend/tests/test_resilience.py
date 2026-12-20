"""Overload and malformed text must produce a clear client error, never a 500."""
import json
from pathlib import Path

import pytest
from httpx import AsyncClient
from sqlalchemy import create_engine

from backend.app import preferences
from backend.app.auth import current_user
from backend.app.main import app
from backend.app.roster import Assignment

pytestmark = pytest.mark.anyio


@pytest.fixture
def student():
    app.dependency_overrides[current_user] = lambda: "A"
    yield
    del app.dependency_overrides[current_user]


async def test_exhausted_connection_pool_asks_the_client_to_retry(client: AsyncClient, student, tmp_path, monkeypatch):
    engine = create_engine(f"sqlite:///{tmp_path}/pool.db", pool_size=1, max_overflow=0, pool_timeout=0.2)
    monkeypatch.setattr(preferences, "database", lambda: engine)
    with engine.connect():  # the only connection stays busy
        response = await client.get("/rounds")
    assert response.status_code == 503
    assert response.headers["retry-after"] == "2"
    assert "busy" in response.json()["detail"].lower()


def test_connection_pool_can_serve_every_worker_thread(monkeypatch):
    # FastAPI runs sync handlers on 40 threads. A smaller pool makes 41 simultaneous students wait.
    monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg://u:p@127.0.0.1:1/x")
    preferences.database.cache_clear()
    try:
        pool = preferences.database().pool
        assert pool.size() + pool._max_overflow >= 40
    finally:
        preferences.database.cache_clear()


@pytest.mark.parametrize("field", ["owner", "slot"])
def test_nul_character_is_rejected_in_roster_ids(field):
    with pytest.raises(ValueError, match="control"):
        Assignment.model_validate({"owner": "A", "slot": "S1", field: "x\u0000y"})


@pytest.mark.parametrize("value", ["A\nB", "A\tB", "\u200bA"])
def test_control_and_invisible_characters_are_rejected(value):
    with pytest.raises(ValueError):
        Assignment.model_validate({"owner": value, "slot": "S1"})


def test_identifiers_are_trimmed_and_length_limited():
    assert Assignment.model_validate({"owner": "  A  ", "slot": " S1"}).owner == "A"
    with pytest.raises(ValueError):
        Assignment.model_validate({"owner": "A" * 201, "slot": "S1"})
    assert Assignment.model_validate({"owner": "A" * 200, "slot": "S1"})


async def test_roster_with_ids_differing_only_by_case_is_rejected(client: AsyncClient, student, monkeypatch):
    monkeypatch.setenv("ORGANIZER_SUBJECTS", "A")
    payload = json.loads(Path("examples/roster.json").read_text())
    payload["organizer"] = "A"
    payload["assignments"] = [{"owner": "ana", "slot": "S1"}, {"owner": "Ana", "slot": "S2"}]
    response = await client.post("/rounds", json=payload)
    assert response.status_code == 422
    assert "differ only" in json.dumps(response.json())
