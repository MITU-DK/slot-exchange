import asyncio
import json
from uuid import UUID

import pytest
from fastapi import HTTPException
from sqlalchemy.dialects import postgresql

from backend.app import live
from backend.app.auth import SESSION, signer
from backend.app.main import app
from backend.app.preferences import PERSONAL

RID = UUID(int=42)
PID = UUID(int=101)
pytestmark = pytest.mark.anyio


@pytest.fixture
def sockets(monkeypatch):
    monkeypatch.setenv("SESSION_SECRET", "t" * 32)
    monkeypatch.setattr(live, "CHECK_INTERVAL", 0.02)
    tasks = []

    async def connect(owner, view="me", origin="https://test"):
        incoming, outgoing = asyncio.Queue(), asyncio.Queue()
        headers = [(b"host", b"test"), (b"origin", origin.encode())]
        if owner:
            headers.append((b"cookie", f"{SESSION}={signer().dumps(owner)}".encode()))
        scope = {
            "type": "websocket", "scheme": "wss", "path": f"/rounds/{RID}/events/{view}",
            "query_string": b"", "headers": headers,
        }
        await incoming.put({"type": "websocket.connect"})
        task = asyncio.create_task(app(scope, incoming.get, outgoing.put))
        tasks.append(task)

        async def receive():
            return await asyncio.wait_for(outgoing.get(), 2)

        async def close():
            await incoming.put({"type": "websocket.disconnect", "code": 1000})
            await asyncio.wait_for(task, 2)

        return receive, close

    yield connect
    for task in tasks:
        if not task.done():
            task.cancel()


async def test_unauthorized_sockets_never_receive_updates(sockets, monkeypatch):
    calls = []

    def denied(rid, owner):
        calls.append((rid, owner))
        raise HTTPException(403)

    monkeypatch.setattr(live, "organizer_status", denied)
    monkeypatch.setattr(live, "personal_round", denied)
    for args in [(None,), ("outsider",), ("A", "status"), ("A", "me", "https://other")]:
        receive, close = await sockets(*args)
        assert (await receive())["type"] == "websocket.close"
        await close()
    assert calls == [(RID, "outsider"), (RID, "A")]


def read_view(db, query, owner):
    statement = query.bindparams(rid=RID, owner=owner).compile(
        dialect=postgresql.dialect(paramstyle="named"), compile_kwargs={"literal_binds": True}
    )
    result = db(f"SELECT row_to_json(r) AS data FROM ({statement}) r;")
    if 'data = "' not in result:
        return None
    row = json.loads(result.split('data = "', 1)[1].split('"\t', 1)[0])
    row.pop("checked_at", None)
    return row


async def test_organizer_window_uses_database_time(round_db):
    def window():
        return read_view(round_db, live.STATUS, "club")["publication_window"]

    assert window() == "ready"
    round_db("UPDATE rounds SET request_cutoff = now() + interval '5 minutes';")
    assert window() == "collecting"
    round_db("UPDATE rounds SET request_cutoff = now() - interval '1 hour', proposal_expiry = now();")
    assert window() == "expired"


async def test_two_views_rollback_isolation_and_reconnect(sockets, offers, monkeypatch):
    # Replay real committed PostgreSQL reads through the ASGI socket sessions.
    views = {}
    def reload():
        for owner in ("A", "C", "B"):
            views[owner] = read_view(offers, PERSONAL, owner)

    reload()
    monkeypatch.setattr(live, "personal_round", lambda rid, owner: views[owner])
    assert read_view(offers, live.STATUS, "A") is None
    refresh = {"type": "websocket.send", "text": "refresh"}

    async def join(owner):
        receive, close = await sockets(owner)
        assert (await receive())["type"] == "websocket.accept"
        assert await receive() == refresh
        return receive, close

    a, close_a = await join("A")
    c, close_c = await join("C")
    b, close_b = await join("B")
    vote = f"SELECT cast_vote('{PID}', 'A', 'accept');"
    offers(f"BEGIN; {vote} ROLLBACK;")
    reload()
    with pytest.raises(asyncio.TimeoutError):
        await asyncio.wait_for(a(), 0.12)
    offers(vote)
    reload()
    assert await a() == await c() == refresh
    assert views["C"]["offer"]["remaining"] == 2
    await close_c()
    for owner in ("C", "D"):
        offers(f"SELECT cast_vote('{PID}', '{owner}', 'accept');")
    reload()
    assert await a() == refresh
    with pytest.raises(asyncio.TimeoutError):
        await asyncio.wait_for(b(), 0.12)
    _, close_new = await join("C")
    assert views["C"]["slot"] == "S4"
    status = live.RoundStatus.model_validate(read_view(offers, live.STATUS, "club"))
    assert status.cycles == ["confirmed", "pending"]
    assert len(status.assignments) == 6
    assert {"owner": "C", "slot": "S4"} in status.model_dump()["assignments"]
    assert "accepts" not in status.model_dump_json()
    await close_a()
    await close_b()
    await close_new()


async def test_schedule_requires_committed_outcomes_and_session_owner(offers, client, monkeypatch):
    import csv
    from backend.app.auth import current_user
    from backend.app.expiry import EXPIRE_BATCH

    path = f"/rounds/{RID}/schedule.csv"
    assert (await client.get(path)).status_code == 401
    monkeypatch.setitem(app.dependency_overrides, current_user, lambda: "club")

    def status(rid, owner):
        assert rid == RID and owner == "club"
        return live.RoundStatus.model_validate(read_view(offers, live.STATUS, owner))

    monkeypatch.setattr(live, "organizer_status", status)
    offers(f"SELECT cast_vote('{PID}', 'A', 'accept');")
    current = status(RID, "club")
    assert current.exchanges[0].responses == 1
    assert current.exchanges[0].slots == ["S1", "S3", "S4"]
    assert current.exchanges[1].responses == 0
    assert (await client.get(path)).status_code == 409
    for actor in ("C", "D"):
        offers(f"SELECT cast_vote('{PID}', '{actor}', 'accept');")
    offers("UPDATE proposals SET expires_at = now() WHERE state = 'pending';")
    assert status(RID, "club").cycles == ["confirmed", "expired"]
    assert (await client.get(path)).status_code == 409
    offers(EXPIRE_BATCH)
    result = await client.get(path)
    assert result.status_code == 200
    assert result.headers["cache-control"] == "no-store"
    assert "attachment" in result.headers["content-disposition"]
    rows = list(csv.DictReader(result.text.splitlines()))
    assert len(rows) == 6
    assert {row["owner"]: row["slot"] for row in rows} == dict(
        A="S3", B="S2", C="S4", D="S1", E="S5", F="S6"
    )


async def test_schedule_rejects_nonorganizer(client, monkeypatch):
    from unittest.mock import MagicMock
    from backend.app.auth import current_user

    monkeypatch.setitem(app.dependency_overrides, current_user, lambda: "A")
    engine = MagicMock()
    execute = engine.connect.return_value.__enter__.return_value.execute
    execute.return_value.mappings.return_value.one_or_none.return_value = None
    monkeypatch.setattr(live, "database", lambda: engine)
    assert (await client.get(f"/rounds/{RID}/schedule.csv?owner=club")).status_code == 403
    execute.assert_called_once_with(live.STATUS, {"rid": RID, "owner": "A"})


async def test_schedule_neutralizes_formula_labels():
    for label in ("=1+2", "  +123", "-1", "@test", "\ttext"):
        assert live.csv_cell(label) == "'" + label
    assert live.csv_cell("001") == "001"


async def test_partial_vote_refreshes_organizer_without_identifying_voter(sockets, offers, monkeypatch):
    def read():
        return live.RoundStatus.model_validate(read_view(offers, live.STATUS, "club"))

    current = read()
    monkeypatch.setattr(live, "organizer_status", lambda rid, owner: current)
    receive, close = await sockets("club", "status")
    assert (await receive())["type"] == "websocket.accept"
    refresh = {"type": "websocket.send", "text": "refresh"}
    assert await receive() == refresh
    offers(f"SELECT cast_vote('{PID}', 'A', 'accept');")
    current = read()
    assert await receive() == refresh
    assert current.cycles == ["pending", "pending"]
    assert [group.responses for group in current.exchanges] == [1, 0]
    assert "decision" not in current.model_dump_json()
    await close()


async def test_only_coordinator_can_export_among_section_delegates(offers, client, monkeypatch):
    from backend.app.auth import current_user
    from backend.app.expiry import EXPIRE_BATCH

    org, section = UUID(int=30), UUID(int=31)
    offers(f"""
        INSERT INTO organizations (id, name, created_by) VALUES ('{org}', 'North', 'club');
        INSERT INTO organization_members VALUES ('{org}', 'teacher', 'member'), ('{org}', 'staff', 'member');
        INSERT INTO academic_sections VALUES ('{section}', '{org}', 'CS', 'IV', 'OS', 'A');
        UPDATE rounds SET organization_id = '{org}', section_id = '{section}';
        INSERT INTO section_delegates (organization_id, section_id, subject, role, granted_by)
            VALUES ('{org}', '{section}', 'teacher', 'faculty', 'club'),
                   ('{org}', '{section}', 'staff', 'coordinator', 'club');
        UPDATE proposals SET expires_at = now() WHERE state = 'pending';
    """)
    offers(EXPIRE_BATCH)

    def status(rid, owner):
        return live.RoundStatus.model_validate(read_view(offers, live.STATUS, owner))

    monkeypatch.setattr(live, "organizer_status", status)
    path = f"/rounds/{RID}/schedule.csv"
    monkeypatch.setitem(app.dependency_overrides, current_user, lambda: "teacher")
    assert (await client.get(path)).status_code == 403
    monkeypatch.setitem(app.dependency_overrides, current_user, lambda: "staff")
    assert (await client.get(path)).status_code == 200
