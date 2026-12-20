import pytest
from httpx import AsyncClient

from backend.app.rounds import Participant

pytestmark = pytest.mark.anyio


async def test_preview_is_stateless(client: AsyncClient, participants: list[Participant]) -> None:
    payload = {"participants": participants}
    first = await client.post("/preview", json=payload)
    assert first.status_code == 200
    assert first.json() == {
        "pairs_first": {"cycles": [["A", "B"]], "proposed_people": 2},
        "best": {"cycles": [["A", "C", "D"], ["B", "E", "F"]], "proposed_people": 6},
    }

    empty = await client.post("/preview", json={"participants": []})
    assert empty.status_code == 200
    assert empty.json() == {
        "pairs_first": {"cycles": [], "proposed_people": 0},
        "best": {"cycles": [], "proposed_people": 0},
    }
    repeat = await client.post("/preview", json=payload)
    assert repeat.json() == first.json()


async def test_unknown_slot_identifies_row(client: AsyncClient, participants: list[Participant]) -> None:
    participants[1]["accepts"] = ["X"]
    response = await client.post("/preview", json={"participants": participants})
    assert response.status_code == 422
    assert response.json()["detail"] == "Row 2: unknown slot X"


async def test_missing_field_identifies_location(client: AsyncClient) -> None:
    response = await client.post("/preview", json={"participants": [{"owner": "A", "slot": "S1"}]})
    assert response.status_code == 422
    assert response.json()["detail"][0]["loc"] == ["body", "participants", 0, "accepts"]


async def test_preview_size_limit(client: AsyncClient) -> None:
    rows = [{"owner": str(i), "slot": f"S{i}", "accepts": []} for i in range(19)]
    allowed = await client.post("/preview", json={"participants": rows[:18]})
    assert allowed.status_code == 200
    rejected = await client.post("/preview", json={"participants": rows})
    assert rejected.status_code == 422
    assert "18 participants" in rejected.json()["detail"]


async def test_versioned_sandbox_is_independent_of_live_rounds(client):
    original = (await client.get("/v1/sandbox")).json()
    result = await client.post("/v1/sandbox/preview", json=original)
    assert result.json()["best"]["proposed_people"] == 6
    for person in original["participants"]:
        person["accepts"] = []
    assert (await client.post("/v1/sandbox/preview", json=original)).json()["best"]["proposed_people"] == 0
    reset = (await client.get("/v1/sandbox")).json()
    assert reset["participants"][0]["accepts"]
