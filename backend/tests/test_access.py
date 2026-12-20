import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import MagicMock
from uuid import UUID

import pytest
from httpx import AsyncClient

from backend.app import preferences
from backend.app.auth import current_user
from backend.app.main import app

ROUND = UUID(int=1)
ME = f"/rounds/{ROUND}/me"
pytestmark = pytest.mark.anyio


@pytest.fixture
def student():
    app.dependency_overrides[current_user] = lambda: "A"
    yield
    del app.dependency_overrides[current_user]


async def test_student_cannot_select_another_owner(client: AsyncClient, student) -> None:
    response = await client.put(ME + "/preferences", json={"owner": "B", "accepts": []})
    assert response.status_code == 422
    assert (await client.get(f"/rounds/{ROUND}/B/preferences")).status_code == 404


async def test_anonymous_access_denied(client: AsyncClient) -> None:
    assert (await client.get(ME)).status_code == 401
    response = await client.put(ME + "/preferences", json={"accepts": []})
    assert response.status_code == 401


async def test_only_configured_organizer_can_create(client, student, monkeypatch):
    payload = json.loads(Path("examples/roster.json").read_text())
    monkeypatch.setenv("ORGANIZER_SUBJECTS", "club-demo")
    assert (await client.post("/rounds", json=payload)).status_code == 403
    payload["organizer"] = "A"
    assert (await client.post("/rounds", json=payload)).status_code == 403
    monkeypatch.setenv("ORGANIZER_SUBJECTS", "A")
    expired = dict(payload, request_cutoff="2000-01-01T00:00:00Z")
    assert (await client.post("/rounds", json=expired)).status_code == 422
    monkeypatch.setattr(preferences, "database", lambda: None)
    monkeypatch.setattr(preferences, "import_roster", lambda engine, roster: ROUND)
    assert (await client.post("/rounds", json=payload)).json() == {"round_id": str(ROUND)}


@pytest.fixture
def connection(monkeypatch):
    # Check the HTTP boundary and parameters here. Real SQL runs in test_preferences.
    engine = MagicMock()
    conn = engine.begin.return_value.__enter__.return_value
    engine.connect.return_value.__enter__.return_value = conn
    monkeypatch.setattr(preferences, "database", lambda: engine)
    return conn


@pytest.fixture
def personal():
    cutoff = datetime(2030, 1, 1, tzinfo=timezone.utc)
    return {
        "title": "Campus interviews", "phase": "open", "offer": None, "request_cutoff": cutoff, "time_zone": "UTC",
        "checked_at": cutoff - timedelta(seconds=1),
        "slot": "S1", "accepts": ["S2"], "available": ["S2", "S3"],
    }


async def test_reads_and_writes_use_only_session_owner(client, student, connection, personal):
    rows = connection.execute.return_value.mappings.return_value
    rows.one_or_none.return_value = rows.one.return_value = personal
    params = {"rid": ROUND, "owner": "A"}
    response = await client.get(ME + "?owner=B")
    assert response.json()["title"] == "Campus interviews"
    assert response.json()["accepts"] == ["S2"]
    assert response.headers["cache-control"] == "no-store"
    connection.execute.assert_called_once_with(preferences.PERSONAL, params)

    response = await client.put(ME + "/preferences?owner=B", json={"accepts": ["S3"]})
    assert response.status_code == 204
    connection.execute.assert_any_call(preferences.CLEAR, params)
    connection.execute.assert_called_with(preferences.ADD, [dict(params, slot="S3")])
    response = await client.put(ME + "/preferences", json={"accepts": []})
    assert response.status_code == 204
    connection.execute.assert_called_with(preferences.CLEAR, params)


async def test_nonmember_cannot_read_or_edit(client, student, connection):
    result = connection.execute.return_value
    result.mappings.return_value.one_or_none.return_value = None
    result.scalar_one_or_none.return_value = None
    assert (await client.get(ME)).status_code == 403
    assert (await client.put(ME + "/preferences", json={"accepts": []})).status_code == 403


async def test_failed_edits_preserve_choices(client, student, connection, personal):
    connection.execute.return_value.mappings.return_value.one.return_value = personal
    for slots in (["S1"], ["S2", "S2"], ["X"]):
        response = await client.put(ME + "/preferences", json={"accepts": slots})
        assert response.status_code == 422
    personal["checked_at"] = personal["request_cutoff"]
    response = await client.put(ME + "/preferences", json={"accepts": []})
    assert response.status_code == 409
    for call in connection.execute.call_args_list:
        assert call.args[0] in (preferences.LOCK, preferences.PERSONAL)


async def test_round_index_requires_session(client):
    assert (await client.get("/rounds")).status_code == 401


async def test_round_index_uses_only_session_identity(client, student, connection, personal):
    connection.execute.return_value.mappings.return_value = [
        {**personal, "title": "Test", "id": ROUND, "organizing": False,
         "proposal_expiry": personal["request_cutoff"] + timedelta(hours=1)}
    ]
    result = await client.get("/rounds?owner=B")
    connection.execute.assert_called_once_with(preferences.MY_ROUNDS, {"owner": "A"})
    assert result.headers["cache-control"] == "no-store"
    assert result.json()[0]["slot"] == "S1"
    assert "accepts" not in result.json()[0]


async def test_read_receipt_ignores_supplied_owner(client, student, connection):
    response = await client.put(f"/rounds/activity/{ROUND}/read?owner=B")
    assert response.status_code == 204
    connection.execute.assert_called_once_with(preferences.MARK_READ, {"owner": "A", "event_id": ROUND})


async def test_rank_validation_precedes_overwrite(client, student, connection, personal):
    connection.execute.return_value.mappings.return_value.one.return_value = personal
    for ranks in [{"S2": 1}, {"S2": 1, "S3": 1}, {"S2": 2, "S3": 3}, {"S2": True, "S3": 2}]:
        response = await client.put(ME + "/preferences", json={"accepts": ["S2", "S3"], "ranks": ranks})
        assert response.status_code == 422
    assert all(call.args[0] is not preferences.CLEAR for call in connection.execute.call_args_list)
