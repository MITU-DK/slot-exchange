from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import text

from backend.app import jobs
from backend.app.live import organizer_status
from backend.app.preferences import Choices, personal_round, save_preferences
from backend.app.publication import Version, plan, publish
from backend.app.roster import Roster, import_roster


@pytest.mark.parametrize("scheduled", [True, False])
def test_matching_policy_survives_freeze_and_publication(isolated_rounds, scheduled):
    engine = isolated_rounds
    now = datetime.now(timezone.utc)
    choices = {"A": "BC", "B": "AD", "C": "DA", "D": "BXC", "X": ""}
    rid = import_roster(engine, Roster.model_validate({
        "organizer": "club", "time_zone": "UTC", "request_cutoff": now + timedelta(minutes=2),
        "proposal_expiry": now + timedelta(minutes=5), "objective": "fairness",
        "assignments": [{"owner": name, "slot": name} for name in choices],
    }))
    for owner, slots in choices.items():
        save_preferences(rid, Choices(accepts=list(slots), ranks={s: i+1 for i, s in enumerate(slots)}), owner)
    assert personal_round(rid, "A").objective == organizer_status(rid, "club").objective == "fairness"
    if scheduled:
        jobs.schedule_preview(rid, jobs.Request(version=0, enabled=True), "club")
    with engine.begin() as conn:
        conn.execute(text("UPDATE rounds SET request_cutoff=now()"))
        conn.execute(text("UPDATE preview_jobs SET run_at=now()"))
    if scheduled:
        assert jobs.run_one(engine)
    frozen = plan(rid, "club")
    assert frozen.slot_cycles == [["A", "C"], ["B", "D"]]
    publish(rid, Version(version=frozen.version), "club")
    assert personal_round(rid, "A").offer.offered_slot == "C"
    with engine.connect() as conn:
        assert conn.scalar(text("SELECT frozen_plan->>'objective' FROM rounds")) == "fairness"


@pytest.mark.anyio
async def test_campus_import_retries_are_atomic_and_scoped(isolated_rounds, provider):
    import asyncio
    from uuid import uuid4
    from fastapi import Response
    from httpx import ASGITransport, AsyncClient
    from backend.app.integrations import NewKey, issue, revoke
    from backend.app.main import app
    from backend.app.organizations import OrganizationName, create_organization, add_member, NewMember

    org = create_organization(OrganizationName(name="Campus"), "club").id
    for name in "AB":
        add_member(org, NewMember(subject=name, role="member"), "club")
    key = issue(org, NewKey(label="Roster", scope="rosters:write"), "club", Response())
    read = issue(org, NewKey(label="Read", scope="rounds:read"), "club", Response())
    now = datetime.now(timezone.utc)
    body = dict(organization_id=str(org), organizer="club", time_zone="UTC",
                request_cutoff=(now + timedelta(minutes=5)).isoformat(),
                proposal_expiry=(now + timedelta(hours=1)).isoformat(),
                assignments=[dict(owner=s, slot=s) for s in "AB"])
    url = "/v1/rosters/" + str(uuid4())
    async with AsyncClient(transport=ASGITransport(app=app), base_url="https://test") as client:
        def upload(payload, token=key.token):
            return client.put(url, json=payload, headers={"Authorization": "Bearer " + token})
        assert (await upload(body, read.token)).status_code == 403
        assert (await upload(dict(body, organization_id=str(uuid4())))).status_code == 403
        assert (await upload(dict(body, organizer="A"))).status_code == 403
        results = await asyncio.gather(upload(body), upload(body))
        assert sorted(r.status_code for r in results) == [200, 201], [r.text for r in results]
        assert results[0].json() == results[1].json()
        assert (await upload(dict(body, title="changed"))).status_code == 409
        revoke(org, key.id, "club")
        assert (await upload(body)).status_code == 401
    with isolated_rounds.connect() as conn:
        assert conn.scalar(text("SELECT count(*) FROM rounds")) == 1
        assert conn.scalar(text("SELECT count(*) FROM organization_history WHERE action='Imported campus roster'")) == 1
