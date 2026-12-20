import json
from pathlib import Path
from unittest.mock import MagicMock
from uuid import UUID

import pytest
from sqlalchemy.dialects import postgresql

from backend.app import votes
from backend.app.auth import current_user
from backend.app.main import app
from backend.app.preferences import PERSONAL

PID = UUID(int=101)


def private_offer(db, owner):
    query = PERSONAL.bindparams(rid=UUID(int=42), owner=owner).compile(
        dialect=postgresql.dialect(paramstyle="named"), compile_kwargs={"literal_binds": True}
    )
    return db(f"SELECT offer FROM ({query}) AS personal;")


def test_partial_consent_retries_and_decline(offers):
    def vote(actor, decision):
        return offers(f"SELECT cast_vote('{PID}', '{actor}', '{decision}') AS result;")

    assert 'result = "forbidden"' in vote("B", "accept")
    assert 'result = "recorded"' in vote("A", "accept")
    assert 'result = "repeat"' in vote("A", "accept")
    assert 'result = "conflict"' in vote("A", "decline")
    assert '"decision" : "accept"' in private_offer(offers, "A")
    other = private_offer(offers, "C")
    assert '"decision" : null' in other and '"remaining" : 2' in other
    assert 'count = "1"' in offers("SELECT count(*) FROM votes;")
    assert 'count = "2"' in offers("SELECT count(*) FROM proposals WHERE state = 'pending';")
    assert 'result = "recorded"' in vote("D", "decline")
    assert 'result = "repeat"' in vote("D", "decline")
    assert 'result = "closed"' in vote("C", "accept")
    assert 'count = "2"' in offers("SELECT count(*) FROM votes;")
    states = offers("SELECT string_agg(state, ',' ORDER BY cycle_number) AS states FROM proposals;")
    assert 'states = "declined,pending"' in states
    saved = offers("SELECT string_agg(owner || slot, ',' ORDER BY owner) AS saved FROM assignments;")
    assert 'saved = "AS1,BS2,CS3,DS4,ES5,FS6"' in saved


def test_expiry_includes_equality(offers):
    assert 'expired = "t"' in offers("SELECT proposal_expired(now(), now()) AS expired;")
    assert 'expired = "f"' in offers(
        "SELECT proposal_expired(now(), now() + interval '1 microsecond') AS expired;"
    )
    offers(f"UPDATE proposals SET expires_at = now() WHERE id = '{PID}';")
    assert '"state" : "expired"' in private_offer(offers, "D")
    assert 'result = "closed"' in offers(f"SELECT cast_vote('{PID}', 'A', 'accept') AS result;")
    assert 'state = "expired"' in offers(f"SELECT state FROM proposals WHERE id = '{PID}';")
    assert 'count = "0"' in offers("SELECT count(*) FROM votes;")


@pytest.mark.anyio
async def test_vote_uses_session_and_rejects_owner_in_body(client, monkeypatch):
    path = f"/proposals/{PID}/votes"
    body = {"decision": "accept"}
    assert (await client.post(path, json=body)).status_code == 401
    monkeypatch.setitem(app.dependency_overrides, current_user, lambda: "A")
    engine = MagicMock()
    monkeypatch.setattr(votes, "database", lambda: engine)
    execute = engine.begin.return_value.__enter__.return_value.execute
    assert (await client.post(path, json=body | {"owner": "D"})).status_code == 422
    execute.assert_not_called()
    for result, status in [("recorded", 204), ("repeat", 204), ("forbidden", 403),
                           ("conflict", 409), ("closed", 409), ("invalidated", 409)]:
        execute.return_value.scalar_one.return_value = result
        assert (await client.post(path, json=body)).status_code == status
        assert execute.call_args.args[1] == {"pid": PID, "actor": "A", "choice": "accept"}


def assert_roster(db, scenario):
    expected = json.loads(Path("examples/expected.json").read_text())[scenario]
    result = db("SELECT json_object_agg(owner, slot) AS roster FROM assignments;")
    raw = result.split('roster = "', 1)[1].split('"\t', 1)[0]
    actual = json.loads(raw)
    assert actual == expected
    assert len(set(actual.values())) == 6


def test_decline_is_independent_of_confirmed_triple(offers):
    other = UUID(int=102)
    offers(f"SELECT cast_vote('{PID}', 'A', 'accept');")
    offers(f"SELECT cast_vote('{PID}', 'C', 'accept');")
    offers(f"SELECT cast_vote('{PID}', 'D', 'decline');")
    for actor in ("B", "E"):
        offers(f"SELECT cast_vote('{other}', '{actor}', 'accept');")
    assert_roster(offers, "before_votes")
    last = f"SELECT cast_vote('{other}', 'F', 'accept') AS result;"
    assert 'result = "recorded"' in offers(last)
    assert_roster(offers, "D_declines_all_others_accept")
    assert '"state" : "confirmed"' in private_offer(offers, "B")
    assert 'result = "repeat"' in offers(last)
    assert_roster(offers, "D_declines_all_others_accept")


def test_changed_owner_invalidates_without_overwriting(offers):
    offers(f"SELECT cast_vote('{PID}', 'A', 'accept');")
    offers(f"SELECT cast_vote('{PID}', 'C', 'accept');")
    offers("UPDATE assignments SET slot = CASE owner WHEN 'A' THEN 'S2' ELSE 'S1' END WHERE owner IN ('A','B');")
    before = "SELECT string_agg(owner || slot, ',' ORDER BY owner) AS saved FROM assignments;"
    assert 'result = "invalidated"' in offers(f"SELECT cast_vote('{PID}', 'D', 'accept') AS result;")
    assert '"state" : "invalidated"' in private_offer(offers, "A")
    assert 'saved = "AS2,BS1,CS3,DS4,ES5,FS6"' in offers(before)


def test_confirmation_failure_rolls_back_assignments_and_last_vote(offers):
    offers(f"SELECT cast_vote('{PID}', 'A', 'accept');")
    offers(f"SELECT cast_vote('{PID}', 'C', 'accept');")
    offers("ALTER TABLE proposals ADD CONSTRAINT fail_confirmation CHECK (state <> 'confirmed');")
    last = f"SELECT cast_vote('{PID}', 'D', 'accept');"
    offers(last, "fail_confirmation")
    assert_roster(offers, "before_votes")
    assert 'count = "2"' in offers("SELECT count(*) FROM votes;")
    assert '"state" : "pending"' in private_offer(offers, "A")
    offers("ALTER TABLE proposals DROP CONSTRAINT fail_confirmation;")
    offers(last)
    assert '"state" : "confirmed"' in private_offer(offers, "A")
    for actor in ("B", "E", "F"):
        offers(f"SELECT cast_vote('{UUID(int=102)}', '{actor}', 'accept');")
    assert_roster(offers, "all_accept")


def test_pair_rotates_only_on_second_acceptance(offers):
    offers(f"DELETE FROM proposal_members WHERE proposal_id = '{PID}' AND owner = 'D';")
    offers("UPDATE proposal_members SET offered_slot = 'S1' WHERE owner = 'C';")
    offers(f"SELECT cast_vote('{PID}', 'A', 'accept');")
    assert_roster(offers, "before_votes")
    offers(f"SELECT cast_vote('{PID}', 'C', 'accept');")
    saved = offers("SELECT string_agg(owner || slot, ',' ORDER BY owner) AS roster FROM assignments;")
    assert 'roster = "AS3,BS2,CS1,DS4,ES5,FS6"' in saved
    assert '"state" : "confirmed"' in private_offer(offers, "C")


def test_session_ends_before_commit_then_final_response_is_retried(offers):
    for actor in ("A", "C"):
        offers(f"SELECT cast_vote('{PID}', '{actor}', 'accept');")
    final = f"SELECT cast_vote('{PID}', 'D', 'accept') AS result;"
    # The standalone PostgreSQL process exits at EOF with the transaction open.
    uncommitted = offers(f"BEGIN; {final} SELECT state FROM proposals WHERE id = '{PID}';")
    assert 'state = "confirmed"' in uncommitted
    assert_roster(offers, "before_votes")
    assert 'count = "2"' in offers("SELECT count(*) FROM votes;")
    assert 'result = "recorded"' in offers(final)
    # Simulate a lost acknowledgement by sending the same request after commit.
    assert 'result = "repeat"' in offers(final)
    assert 'count = "3"' in offers("SELECT count(*) FROM votes;")
    saved = offers("SELECT string_agg(owner || slot, ',' ORDER BY owner) AS saved FROM assignments;")
    assert 'saved = "AS3,BS2,CS4,DS1,ES5,FS6"' in saved


@pytest.mark.parametrize(("offset", "result"), [(0, "schedule_conflict"), (60, "recorded")])
def test_final_vote_rechecks_other_rounds_without_partial_moves(offers, offset, result):
    other = UUID(int=77)
    offers(f"""
        UPDATE slots SET starts_at = '2035-05-04 10:00Z', ends_at = '2035-05-04 11:00Z'
        WHERE slot = 'S3';
        SELECT cast_vote('{PID}', 'A', 'accept');
        SELECT cast_vote('{PID}', 'C', 'accept');
        INSERT INTO rounds (id, organizer, time_zone, request_cutoff, proposal_expiry)
        VALUES ('{other}', 'club', 'UTC', now(), now() + interval '1 hour');
        INSERT INTO slots VALUES ('{other}', 'Lab',
            timestamptz '2035-05-04 10:00Z' + interval '{offset} minutes',
            timestamptz '2035-05-04 11:00Z' + interval '{offset} minutes');
        INSERT INTO assignments VALUES ('{other}', 'A', 'Lab');
    """)
    assert f'result = "{result}"' in offers(f"SELECT cast_vote('{PID}', 'D', 'accept') AS result;")
    expected = "S1,S3,S4" if offset == 0 else "S3,S4,S1"
    assert f'held = "{expected}"' in offers(f"""
        SELECT string_agg(slot, ',' ORDER BY owner) AS held FROM assignments
        WHERE round_id = '{UUID(int=42)}' AND owner IN ('A','C','D');
    """)
