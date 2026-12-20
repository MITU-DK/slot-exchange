import json
from unittest.mock import MagicMock
from uuid import UUID

import pytest
from sqlalchemy.dialects import postgresql

from backend.app import publication
from backend.app.auth import current_user
from backend.app.main import app
from backend.app.preferences import PERSONAL
from backend.app.bounded import live_plans
from backend.app.publication import FREEZE, PUBLISH, serialize_plan

RID = UUID(int=42)


def snapshot(rows):
    return serialize_plan(rows, live_plans(rows, set()))


def sql(statement, **params) -> str:
    bound = statement.bindparams(rid=RID, **params)
    return str(bound.compile(
        dialect=postgresql.dialect(paramstyle="named"), compile_kwargs={"literal_binds": True}
    )).strip() + ";"


def test_private_publication(round_db, participants):
    db = round_db
    frozen = snapshot(participants)
    freeze = sql(FREEZE, owner="club", plan=json.dumps(frozen))
    assert 'snapshot_version = "1"' in db(freeze)
    assert 'snapshot_version = "' not in db(freeze)
    personal = sql(PERSONAL, owner="A").removesuffix(";")
    assert 'hidden = "t"' in db(f"SELECT offer IS NULL AS hidden FROM ({personal}) t;")
    for owner, version in [("club", 0), ("A", 1)]:
        db(sql(PUBLISH, owner=owner, version=version))
        assert 'count = "0"' in db("SELECT count(*) FROM proposals;")
    publish = sql(PUBLISH, owner="club", version=1)
    assert str(RID) in db(publish)
    assert str(RID) not in db(publish)
    assert 'count = "2"' in db("SELECT count(*) FROM proposals;")
    assert 'count = "6"' in db("SELECT count(*) FROM proposal_members;")
    assert 'count = "6"' in db("SELECT count(*) FROM round_activity WHERE kind = 'offered';")
    for owner, offered in zip("ABCDEF", ["S3", "S5", "S4", "S1", "S6", "S2"]):
        result = db(sql(PERSONAL, owner=owner))
        assert result.count("offered_slot") == 1
        assert f'"offered_slot" : "{offered}"' in result
    saved = db("SELECT string_agg(owner || slot, ',' ORDER BY owner) AS roster FROM assignments;")
    assert 'roster = "AS1,BS2,CS3,DS4,ES5,FS6"' in saved


def test_failed_member_insert_rolls_back_publication(round_db, participants):
    frozen = snapshot(participants)
    frozen["cycles"][1][2]["offered"] = "missing"
    round_db(sql(FREEZE, owner="club", plan=json.dumps(frozen)))
    round_db(sql(PUBLISH, owner="club", version=1), "foreign key")
    assert 'phase = "frozen"' in round_db("SELECT phase FROM rounds;")
    assert 'count = "0"' in round_db("SELECT count(*) FROM proposals;")
    assert 'count = "0"' in round_db("SELECT count(*) FROM proposal_members;")


@pytest.mark.anyio
async def test_api_rejects_stale_versions_even_on_retry(client, monkeypatch, participants):
    monkeypatch.setitem(app.dependency_overrides, current_user, lambda: "club")
    engine = MagicMock()
    monkeypatch.setattr(publication, "database", lambda: engine)
    execute = engine.begin.return_value.__enter__.return_value.execute
    record = execute.return_value.mappings.return_value.one_or_none
    path = f"/rounds/{RID}"
    record.return_value = None
    assert (await client.post(path + "/plan")).status_code == 403
    assert (await client.post(path + "/publish", json={"version": 1})).status_code == 403
    record.return_value = {
        "phase": "published", "snapshot_version": 1, "frozen_plan": snapshot(participants)
    }
    result = await client.post(path + "/plan")
    assert result.json() == {
        "version": 1, "published": True, "greedy_count": 2, "upper_bound": 6, "stop": "proved",
        "greedy_slot_cycles": [["S1", "S2"]],
        "slot_cycles": [["S1", "S3", "S4"], ["S2", "S5", "S6"]],
    }
    del record.return_value["frozen_plan"]["greedy_slot_cycles"]
    legacy = (await client.post(path + "/plan")).json()
    assert legacy["greedy_slot_cycles"] is None and legacy["greedy_count"] == 2
    assert (await client.post(path + "/publish", json={"version": 0})).status_code == 409
    assert (await client.post(path + "/publish", json={"version": 1})).status_code == 204
    assert all(call.args[0] in (publication.LOCK, publication.READ_PLAN) for call in execute.call_args_list)


def test_publication_window_and_empty_plan(round_db):
    db = round_db
    freeze = sql(FREEZE, owner="club", plan=json.dumps(snapshot([])))
    db("UPDATE rounds SET request_cutoff = now() + interval '10 minutes';")
    assert 'snapshot_version = "' not in db(freeze)
    db("UPDATE rounds SET request_cutoff = now() - interval '1 hour';")
    assert 'snapshot_version = "1"' in db(freeze)
    db("UPDATE rounds SET proposal_expiry = now();")
    assert str(RID) not in db(sql(PUBLISH, owner="club", version=1))
    assert 'phase = "frozen"' in db("SELECT phase FROM rounds;")
    db("UPDATE rounds SET proposal_expiry = now() + interval '1 hour';")
    assert str(RID) in db(sql(PUBLISH, owner="club", version=1))
    assert 'count = "0"' in db("SELECT count(*) FROM proposals;")
