"""The query behind GET /me checks other rounds for time clashes only when the student has other rounds."""

from contextlib import AsyncExitStack
from datetime import datetime, timedelta, timezone

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text

from backend.app.main import app
from backend.app.preferences import PERSONAL


async def login(stack, provider, owner):
    api = await stack.enter_async_context(AsyncClient(transport=ASGITransport(app=app), base_url="https://test"))
    nonce = (await api.get("/auth/session")).json()["nonce"]
    assert (await api.post("/auth/google", json={"credential": provider(owner, nonce)},
                           headers={"X-Login-Nonce": nonce})).status_code == 204
    return api


def when(hour, minute=0):
    return datetime(2035, 1, 1, hour, minute, tzinfo=timezone.utc).isoformat()


async def timed_round(club, title, seats):
    now = datetime.now(timezone.utc)
    created = await club.post("/rounds", json={
        "title": title, "organizer": "club", "time_zone": "UTC",
        "request_cutoff": (now + timedelta(minutes=30)).isoformat(),
        "proposal_expiry": (now + timedelta(hours=2)).isoformat(),
        "assignments": [{"owner": owner, "slot": slot, "starts_at": start, "ends_at": end}
                        for owner, slot, start, end in seats],
    })
    assert created.status_code == 201, created.text
    return created.json()["round_id"]


@pytest.mark.anyio
async def test_a_slot_that_clashes_with_the_students_other_round_is_listed_and_refused(isolated_rounds, provider):
    async with AsyncExitStack() as stack:
        club = await login(stack, provider, "club")
        student = await login(stack, provider, "X")
        await timed_round(club, "Other round", [("X", "b", when(10), when(11)), ("Z", "z", when(16), when(17))])
        rid = await timed_round(club, "This round", [
            ("X", "a", when(9), when(10)), ("Y", "clash", when(10, 15), when(10, 45)), ("W", "free", when(14), when(15))])
        me = (await student.get(f"/rounds/{rid}/me")).json()
        assert me["conflicts"] == ["clash"]
        assert sorted(me["available"]) == ["clash", "free"]
        refused = await student.put(f"/rounds/{rid}/me/preferences", json={"accepts": ["clash"]})
        assert refused.status_code == 409 and "overlaps" in refused.json()["detail"]
        assert (await student.put(f"/rounds/{rid}/me/preferences", json={"accepts": ["free"]})).status_code == 204


@pytest.mark.anyio
async def test_a_student_in_one_round_costs_no_clash_checks(isolated_rounds, provider):
    async with AsyncExitStack() as stack:
        club = await login(stack, provider, "club")
        rid = await timed_round(club, "Only round", [(f"s{i}", f"slot{i}", when(9 + i % 8), when(10 + i % 8)) for i in range(40)])
    with isolated_rounds.connect() as conn:
        conn.execute(text("SET track_functions = 'all'"))
        def calls():
            conn.execute(text("SELECT pg_stat_force_next_flush()")); conn.commit()
            return conn.scalar(text("SELECT coalesce(sum(calls), 0) FROM pg_stat_user_functions WHERE funcname = 'slot_conflicts' "
                                    "AND schemaname = current_schema()"))
        before = calls()
        row = conn.execute(PERSONAL, {"rid": rid, "owner": "s3"}).mappings().one()
        conn.commit()
        assert row["conflicts"] == []
        assert calls() - before == 0
