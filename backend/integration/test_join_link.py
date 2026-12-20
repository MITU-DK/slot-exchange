"""A student turns a placeholder seat into their own by opening a single-use link from the organizer."""

from contextlib import AsyncExitStack
from datetime import datetime, timedelta, timezone

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text

from backend.app.main import app


async def login(stack, provider, owner):
    api = await stack.enter_async_context(AsyncClient(transport=ASGITransport(app=app), base_url="https://test"))
    nonce = (await api.get("/auth/session")).json()["nonce"]
    result = await api.post("/auth/google", json={"credential": provider(owner, nonce)},
                            headers={"X-Login-Nonce": nonce})
    assert result.status_code == 204
    return api


async def make_round(club):
    now = datetime.now(timezone.utc)
    roster = {
        "organizer": "club", "time_zone": "UTC",
        "request_cutoff": (now + timedelta(minutes=5)).isoformat(),
        "proposal_expiry": (now + timedelta(hours=1)).isoformat(),
        "assignments": [{"owner": f"seat-{i}", "slot": f"S{i}"} for i in (1, 2, 3)],
    }
    created = await club.post("/rounds", json=roster)
    assert created.status_code == 201
    return created.json()["round_id"]


def owners(engine, rid):
    with engine.connect() as conn:
        return {row[0] for row in conn.execute(text("SELECT owner FROM assignments WHERE round_id = :r"), {"r": rid})}


@pytest.mark.anyio
async def test_a_student_claims_their_seat_with_the_link_and_keeps_its_choices(isolated_rounds, provider):
    async with AsyncExitStack() as stack:
        club = await login(stack, provider, "club")
        rid = await make_round(club)
        made = await club.post(f"/rounds/{rid}/join-links", json={"owner": "seat-1"})
        assert made.status_code == 201
        code = made.json()["code"]
        # The organizer saved this seat's choices before the student arrived. They must follow the seat.
        with isolated_rounds.begin() as conn:
            conn.execute(text("INSERT INTO preferences (round_id, owner, slot) VALUES (:r, 'seat-1', 'S2')"), {"r": rid})
        student = await login(stack, provider, "student-a")
        claimed = await student.post("/rounds/join", json={"code": code})
        assert claimed.status_code == 200
        assert claimed.json() == {"round_id": rid}
        assert owners(isolated_rounds, rid) == {"student-a", "seat-2", "seat-3"}
        me = (await student.get(f"/rounds/{rid}/me")).json()
        assert me["slot"] == "S1" and me["accepts"] == ["S2"]


@pytest.mark.anyio
async def test_a_link_works_once_and_only_the_organizer_can_make_it(isolated_rounds, provider):
    async with AsyncExitStack() as stack:
        club = await login(stack, provider, "club")
        rid = await make_round(club)
        stranger = await login(stack, provider, "stranger")
        assert (await stranger.post(f"/rounds/{rid}/join-links", json={"owner": "seat-1"})).status_code == 403
        assert (await club.post(f"/rounds/{rid}/join-links", json={"owner": "nobody"})).status_code == 404
        code = (await club.post(f"/rounds/{rid}/join-links", json={"owner": "seat-1"})).json()["code"]
        first = await login(stack, provider, "student-a")
        second = await login(stack, provider, "student-b")
        assert (await first.post("/rounds/join", json={"code": code})).status_code == 200
        used = await second.post("/rounds/join", json={"code": code})
        assert used.status_code == 409
        assert "already used" in used.json()["detail"]
        assert (await second.post("/rounds/join", json={"code": "not-a-real-code"})).status_code == 404
        assert "student-b" not in owners(isolated_rounds, rid)


@pytest.mark.anyio
async def test_a_new_link_replaces_the_old_one_for_the_same_seat(isolated_rounds, provider):
    async with AsyncExitStack() as stack:
        club = await login(stack, provider, "club")
        rid = await make_round(club)
        old = (await club.post(f"/rounds/{rid}/join-links", json={"owner": "seat-1"})).json()["code"]
        new = (await club.post(f"/rounds/{rid}/join-links", json={"owner": "seat-1"})).json()["code"]
        assert old != new
        student = await login(stack, provider, "student-a")
        assert (await student.post("/rounds/join", json={"code": old})).status_code == 404
        assert (await student.post("/rounds/join", json={"code": new})).status_code == 200


@pytest.mark.anyio
async def test_nobody_can_claim_a_seat_after_the_round_is_frozen_or_hold_two_seats(isolated_rounds, provider):
    async with AsyncExitStack() as stack:
        club = await login(stack, provider, "club")
        rid = await make_round(club)
        one = (await club.post(f"/rounds/{rid}/join-links", json={"owner": "seat-1"})).json()["code"]
        two = (await club.post(f"/rounds/{rid}/join-links", json={"owner": "seat-2"})).json()["code"]
        three = (await club.post(f"/rounds/{rid}/join-links", json={"owner": "seat-3"})).json()["code"]
        student = await login(stack, provider, "student-a")
        assert (await student.post("/rounds/join", json={"code": one})).status_code == 200
        twice = await student.post("/rounds/join", json={"code": two})
        assert twice.status_code == 409 and "already have a seat" in twice.json()["detail"]
        with isolated_rounds.begin() as conn:
            conn.execute(text("UPDATE rounds SET phase = 'frozen' WHERE id = :r"), {"r": rid})
        late = await login(stack, provider, "student-b")
        refused = await late.post("/rounds/join", json={"code": three})
        assert refused.status_code == 409 and "before the round is frozen" in refused.json()["detail"]
        assert owners(isolated_rounds, rid) == {"student-a", "seat-2", "seat-3"}
        # Making new links is also closed once the round is frozen.
        assert (await club.post(f"/rounds/{rid}/join-links", json={"owner": "seat-3"})).status_code == 409


@pytest.mark.anyio
async def test_a_claimed_seat_cannot_be_handed_to_someone_else_with_a_new_link(isolated_rounds, provider):
    async with AsyncExitStack() as stack:
        club = await login(stack, provider, "club")
        rid = await make_round(club)
        code = (await club.post(f"/rounds/{rid}/join-links", json={"owner": "seat-1"})).json()["code"]
        student = await login(stack, provider, "student-a")
        assert (await student.post("/rounds/join", json={"code": code})).status_code == 200
        again = await club.post(f"/rounds/{rid}/join-links", json={"owner": "student-a"})
        assert again.status_code == 409 and "already claimed" in again.json()["detail"]
        assert owners(isolated_rounds, rid) == {"student-a", "seat-2", "seat-3"}
