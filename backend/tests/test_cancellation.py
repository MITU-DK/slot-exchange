from unittest.mock import MagicMock
from uuid import UUID

import pytest

from backend.app import publication
from backend.app.auth import current_user
from backend.app.main import app

RID = UUID(int=42)


def sql(statement, owner="club", **values):
    return str(statement.bindparams(rid=RID, owner=owner, **values).compile(
        compile_kwargs={"literal_binds": True}
    )) + ";"


@pytest.mark.parametrize("phase", ["open", "frozen"])
def test_cancellation_is_atomic_and_blocks_publication(round_db, phase):
    round_db(f"UPDATE rounds SET phase = '{phase}', snapshot_version = 1;")
    cancel = sql(publication.CANCEL)
    assert str(RID) not in round_db(sql(publication.CANCEL, owner="A"))
    round_db(f"BEGIN; {cancel} ROLLBACK;")
    assert 'count = "0"' in round_db("SELECT count(*) FROM round_activity WHERE kind = 'cancelled';")
    assert str(RID) in round_db(cancel)
    assert str(RID) not in round_db(cancel)
    assert str(RID) not in round_db(sql(publication.PUBLISH, version=1))
    assert 'phase = "cancelled"' in round_db("SELECT phase FROM rounds;")
    assert 'count = "6"' in round_db("SELECT count(*) FROM round_activity WHERE kind = 'cancelled';")
    assert 'count = "0"' in round_db("SELECT count(*) FROM proposals;")
    assert 'slots = "AS1,BS2,CS3,DS4,ES5,FS6"' in round_db(
        "SELECT string_agg(owner || slot, ',' ORDER BY owner) AS slots FROM assignments;"
    )


def test_published_round_cannot_be_cancelled(offers):
    assert str(RID) not in offers(sql(publication.CANCEL))
    assert 'phase = "published"' in offers("SELECT phase FROM rounds;")
    assert 'count = "0"' in offers("SELECT count(*) FROM round_activity WHERE kind = 'cancelled';")


@pytest.mark.anyio
async def test_cancel_permissions_and_stale_plan(client, monkeypatch):
    path = f"/rounds/{RID}"
    assert (await client.post(path + "/cancel")).status_code == 401
    monkeypatch.setitem(app.dependency_overrides, current_user, lambda: "club")
    engine = MagicMock()
    monkeypatch.setattr(publication, "database", lambda: engine)
    execute = engine.begin.return_value.__enter__.return_value.execute
    row = execute.return_value.mappings.return_value.one_or_none
    row.return_value = None
    assert (await client.post(path + "/cancel")).status_code == 403
    execute.assert_called_once_with(publication.LOCK, {"rid": RID, "owner": "club"})
    row.return_value = {"phase": "published"}
    execute.return_value.scalar_one_or_none.return_value = None
    assert (await client.post(path + "/cancel")).status_code == 409
    row.return_value = {"phase": "open"}
    execute.return_value.scalar_one_or_none.return_value = RID
    assert (await client.post(path + "/cancel")).status_code == 204
    row.return_value = {"phase": "cancelled"}
    assert (await client.post(path + "/cancel")).status_code == 204
    assert (await client.post(path + "/plan")).status_code == 409
    assert (await client.post(path + "/publish", json={"version": 1})).status_code == 409
