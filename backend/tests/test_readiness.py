from unittest.mock import MagicMock

import pytest
from sqlalchemy.exc import OperationalError

from backend.app import readiness

pytestmark = pytest.mark.anyio


@pytest.fixture
def revision(monkeypatch):
    monkeypatch.setenv("SESSION_SECRET", "x" * 32)
    monkeypatch.delenv("GOOGLE_CLIENT_ID", raising=False)
    monkeypatch.delenv("AUTH_MODE", raising=False)
    engine = MagicMock()
    monkeypatch.setattr(readiness, "database", lambda: engine)
    scalar = engine.connect.return_value.__enter__.return_value.execute.return_value.scalar_one
    scalar.return_value = readiness.expected_revision()
    return scalar


async def test_demo_and_required_login(client, revision, monkeypatch):
    response = await client.get("/ready")
    assert response.json() == {"status": "ready", "authentication": "demo"}
    assert response.headers["cache-control"] == "no-store"
    monkeypatch.setenv("AUTH_MODE", "google")
    assert (await client.get("/ready")).status_code == 503
    monkeypatch.setenv("GOOGLE_CLIENT_ID", "test-client")
    assert (await client.get("/ready")).json()["authentication"] == "google"
    monkeypatch.setenv("AUTH_MODE", "typo")
    assert (await client.get("/ready")).status_code == 503


async def test_unavailable_or_outdated_database(client, revision):
    revision.return_value = "old"
    assert (await client.get("/ready")).status_code == 503
    revision.side_effect = OperationalError("private-details", {}, RuntimeError())
    response = await client.get("/ready")
    assert response.status_code == 503
    assert "private-details" not in response.text


async def test_missing_signer(client, revision, monkeypatch):
    monkeypatch.delenv("SESSION_SECRET")
    assert (await client.get("/ready")).status_code == 503
    revision.assert_not_called()
