"""Run against TEST_DATABASE_URL only. A whole class saving choices at once must not see server errors."""
import asyncio
import secrets
import time
from datetime import datetime, timedelta, timezone

import httpx
import pytest
from sqlalchemy import text

from backend.app.roster import Roster, import_roster
from test_scale_live import cookie, server


@pytest.mark.anyio
async def test_200_students_save_choices_at_the_same_time(isolated_rounds, monkeypatch):
    monkeypatch.setenv("SESSION_SECRET", secrets.token_hex(32))
    now = datetime.now(timezone.utc)
    people = [f"p{i:03}" for i in range(200)]
    rid = import_roster(isolated_rounds, Roster.model_validate({
        "organizer": "club", "time_zone": "UTC", "request_cutoff": now + timedelta(minutes=5),
        "proposal_expiry": now + timedelta(minutes=10),
        "assignments": [{"owner": name, "slot": name} for name in people],
    }))
    gate = asyncio.Semaphore(100)

    async def save(client: httpx.AsyncClient, i: int) -> httpx.Response:
        async with gate:
            return await client.put(f"/rounds/{rid}/me/preferences", headers={"Cookie": cookie(people[i])},
                                    json={"accepts": [people[(i + 1) % 200], people[(i + 7) % 200]]})

    def hold_round_lock(seconds: float) -> None:
        # Stands in for any slow organizer action: edits queue behind the round row.
        with isolated_rounds.begin() as conn:
            conn.execute(text("SELECT 1 FROM rounds WHERE id=:r FOR UPDATE"), {"r": rid})
            time.sleep(seconds)

    async with server() as (client, _):
        holder = asyncio.create_task(asyncio.to_thread(hold_round_lock, 4))
        await asyncio.sleep(.5)
        answers = await asyncio.gather(*(save(client, i) for i in range(200)))
        await holder
    failed = [(r.status_code, r.text[:60]) for r in answers if r.status_code != 204]
    assert not failed, f"{len(failed)} of 200 students were turned away: {failed[:3]}"
