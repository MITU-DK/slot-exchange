import json
from uuid import UUID

import pytest

from backend.app.preferences import MARK_READ, MY_ROUNDS, RoundSummary


def history(db, owner):
    query = MY_ROUNDS.bindparams(owner=owner).compile(compile_kwargs={"literal_binds": True})
    result = db(f"SELECT row_to_json(r) AS data FROM ({query}) r;")
    row = json.loads(result.split('data = "', 1)[1].split('"\t', 1)[0])
    return RoundSummary.model_validate(row).activity


def test_assignment_and_unmatched_publication(round_db):
    round_db("UPDATE rounds SET request_cutoff = now() + interval '5 minutes';")
    assert history(round_db, "A")[0].unread
    round_db("UPDATE rounds SET phase = 'published';")
    assert [(e.kind, e.unread) for e in history(round_db, "A")] == [
        ("unmatched", True), ("assigned", False)
    ]
    assert not history(round_db, "club")


def test_private_read_state_and_outcome_retries(offers):
    offer = history(offers, "A")[0]
    assert offer.kind == "offered" and offer.unread

    def read(owner):
        query = MARK_READ.bindparams(event_id=offer.id, owner=owner)
        offers(str(query.compile(compile_kwargs={"literal_binds": True})) + ";")

    read("B")
    assert history(offers, "A")[0].unread
    read("A")
    assert not history(offers, "A")[0].unread
    assert history(offers, "C")[0].unread
    pid = UUID(int=101)
    offers(f"SELECT cast_vote('{pid}', 'C', 'accept');")
    assert not history(offers, "C")[0].unread
    offers(f"SELECT cast_vote('{pid}', 'A', 'accept');")
    last = f"SELECT cast_vote('{pid}', 'D', 'accept');"
    offers(f"BEGIN; {last} ROLLBACK;")
    assert history(offers, "A")[0].kind == "offered"
    offers(last)
    offers(last)
    read("A")
    assert [(e.kind, e.unread) for e in history(offers, "A")] == [
        ("confirmed", True), ("offered", False), ("assigned", False)
    ]
    assert history(offers, "B")[0].kind == "offered"


@pytest.mark.anyio
async def test_anonymous_read_denied(client):
    assert (await client.put(f"/rounds/activity/{UUID(int=9)}/read")).status_code == 401


def test_decline_and_expiry_stop_offer_notices(offers):
    from backend.app.expiry import EXPIRE_BATCH

    offers(f"SELECT cast_vote('{UUID(int=101)}', 'A', 'decline');")
    offers("UPDATE proposals SET expires_at = now() WHERE cycle_number = 2;")
    assert not history(offers, "B")[0].unread
    offers(EXPIRE_BATCH)
    for owner, kind in (("C", "declined"), ("B", "expired")):
        events = history(offers, owner)
        assert [event.kind for event in events if event.unread] == [kind]
