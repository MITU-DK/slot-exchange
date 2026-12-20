"""A signed-in visitor can rehearse one real exchange on a six-person round, without organizer rights."""

from contextlib import AsyncExitStack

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


def slots(engine, rid):
    with engine.connect() as conn:
        return dict(conn.execute(text("SELECT owner, slot FROM assignments WHERE round_id = :r"), {"r": rid}).all())


@pytest.mark.anyio
async def test_accepting_completes_the_visitors_three_way_swap(isolated_rounds, provider):
    async with AsyncExitStack() as stack:
        visitor = await login(stack, provider, "visitor")
        created = await visitor.post("/rounds/sample")
        assert created.status_code == 201
        rid = created.json()["round_id"]
        # B, E and F answered "accept" together, so their separate rotation is already final.
        assert slots(isolated_rounds, rid) == {
            "visitor": "09:00", "sample-C": "10:00", "sample-D": "10:30",
            "sample-B": "11:00", "sample-E": "11:30", "sample-F": "09:30",
        }

        me = (await visitor.get(f"/rounds/{rid}/me")).json()
        assert me["slot"] == "09:00"
        assert me["offer"]["offered_slot"] == "10:00"
        assert me["offer"]["state"] == "pending"
        assert me["offer"]["remaining"] == 1  # the other five already answered

        vote = await visitor.post(f"/proposals/{me['offer']['proposal_id']}/votes", json={"decision": "accept"})
        assert vote.status_code == 204
        assert slots(isolated_rounds, rid) == {
            "visitor": "10:00", "sample-C": "10:30", "sample-D": "09:00",
            "sample-B": "11:00", "sample-E": "11:30", "sample-F": "09:30",
        }


@pytest.mark.anyio
async def test_declining_leaves_the_visitor_and_the_other_two_where_they_were(isolated_rounds, provider):
    async with AsyncExitStack() as stack:
        visitor = await login(stack, provider, "visitor")
        rid = (await visitor.post("/rounds/sample")).json()["round_id"]
        offer = (await visitor.get(f"/rounds/{rid}/me")).json()["offer"]
        assert (await visitor.post(f"/proposals/{offer['proposal_id']}/votes",
                                   json={"decision": "decline"})).status_code == 204
        after = slots(isolated_rounds, rid)
        assert after["visitor"] == "09:00" and after["sample-C"] == "10:00" and after["sample-D"] == "10:30"
        # The separate rotation of the other three had already been accepted by all of them.
        assert (after["sample-B"], after["sample-E"], after["sample-F"]) == ("11:00", "11:30", "09:30")


@pytest.mark.anyio
async def test_each_visitor_gets_three_sample_rounds_and_sees_only_their_own(isolated_rounds, provider):
    async with AsyncExitStack() as stack:
        visitor = await login(stack, provider, "visitor")
        other = await login(stack, provider, "someone-else")
        ids = []
        for _ in range(3):
            created = await visitor.post("/rounds/sample")
            assert created.status_code == 201
            ids.append(created.json()["round_id"])
        assert len(set(ids)) == 3
        fourth = await visitor.post("/rounds/sample")
        assert fourth.status_code == 409
        assert "3 sample rounds" in fourth.json()["detail"]
        # The limit is per person: another visitor is unaffected and cannot open this round.
        assert (await other.post("/rounds/sample")).status_code == 201
        assert (await other.get(f"/rounds/{ids[0]}/me")).status_code == 403
        assert (await other.get(f"/rounds/{ids[0]}/status")).status_code == 403


@pytest.mark.anyio
async def test_the_sample_does_not_let_a_visitor_create_a_real_round(isolated_rounds, provider):
    async with AsyncExitStack() as stack:
        visitor = await login(stack, provider, "visitor")
        assert (await visitor.post("/rounds/sample")).status_code == 201
        roster = {"organizer": "visitor", "time_zone": "UTC",
                  "request_cutoff": "2035-01-01T10:00:00Z", "proposal_expiry": "2035-01-01T12:00:00Z",
                  "assignments": [{"owner": "visitor", "slot": "S1"}, {"owner": "x", "slot": "S2"}]}
        assert (await visitor.post("/rounds", json=roster)).status_code == 403
