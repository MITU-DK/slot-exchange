"""Run against TEST_DATABASE_URL only. Every test gets a fresh migrated schema."""
import asyncio
import secrets
import socket
import subprocess
import sys
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from time import monotonic

import httpx
import pytest
from sqlalchemy import event, text

from backend.app.auth import SESSION, signer
from backend.app.main import app
from backend.app.preferences import Choices, save_preferences
from backend.app.publication import Version, plan, publish
from backend.app.roster import Roster, import_roster
from backend.app.signals import lifespan, signals
from backend.app.waitlist import join


def cookie(owner):
    return SESSION + "=" + signer().dumps(owner)


@pytest.mark.anyio
async def test_idle_200_sockets(isolated_rounds, monkeypatch):
    """Count actual revision queries from the fallback and LISTEN paths, excluding handshake."""
    engine = isolated_rounds
    monkeypatch.setenv("SESSION_SECRET", secrets.token_hex(32))
    checks = []

    @event.listens_for(engine, "before_cursor_execute")
    def count(conn, cursor, statement, *args):
        if "SELECT revision FROM inbox_versions" in statement:
            checks.append(monotonic())

    async def connect(i):
        incoming, outgoing = asyncio.Queue(), asyncio.Queue()
        await incoming.put({"type": "websocket.connect"})
        scope = dict(type="websocket", scheme="wss", path="/rounds/events/inbox", query_string=b"",
                     headers=[(b"host", b"test"), (b"origin", b"https://test"),
                              (b"cookie", cookie(str(i)).encode())])
        task = asyncio.create_task(app(scope, incoming.get, outgoing.put))
        assert (await outgoing.get())["type"] == "websocket.accept"
        assert (await outgoing.get())["text"] == "refresh"
        return incoming, outgoing, task

    async def measure():
        checks.clear()
        start = monotonic()
        await asyncio.sleep(6.1)
        return len(checks), round(monotonic() - start, 2)

    @asynccontextmanager
    async def sessions():
        checks.clear()
        clients = await asyncio.wait_for(asyncio.gather(*(connect(i) for i in range(200))), 15)
        try:
            assert len(checks) == 200
            yield clients
        finally:
            for incoming, _, _ in clients:
                await incoming.put({"type": "websocket.disconnect", "code": 1000})
            await asyncio.gather(*(task for _, _, task in clients))

    async with sessions():
        before = await measure()
    async with lifespan(app):
        async with asyncio.timeout(10):
            while not signals.connected:
                await asyncio.sleep(.05)
        async with sessions() as clients:
            after = await measure()
            print(f"200 inbox sockets (checks, seconds): polling={before}, LISTEN={after}")
            assert before[0] >= 400 and after[0] == 0
            with engine.begin() as c:
                c.execute(text("INSERT INTO inbox_versions VALUES ('42', 1)"))
            assert (await asyncio.wait_for(clients[42][1].get(), 2))["text"] == "refresh"
            assert len(checks) == 1


@asynccontextmanager
async def server():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        url = f"http://127.0.0.1:{sock.getsockname()[1]}"
        proc = subprocess.Popen([sys.executable, "-m", "uvicorn", "backend.app.main:app",
                                 "--fd", str(sock.fileno()), "--no-access-log", "--log-level", "warning"],
                                pass_fds=(sock.fileno(),))
        try:
            async with httpx.AsyncClient(base_url=url, trust_env=False, timeout=15,
                                         limits=httpx.Limits(max_connections=210)) as client:
                async with asyncio.timeout(12):
                    while True:
                        try:
                            if (await client.get("/openapi.json")).status_code == 200:
                                break
                        except httpx.ConnectError:
                            pass
                        await asyncio.sleep(.05)
                yield client, proc
        finally:
            if proc.poll() is None:
                proc.kill()
            proc.wait(timeout=5)


def full_round(engine):
    now = datetime.now(timezone.utc)
    people = [f"p{i:03}" for i in range(200)]
    rid = import_roster(engine, Roster.model_validate({
        "organizer": "club", "time_zone": "UTC", "request_cutoff": now + timedelta(minutes=2),
        "proposal_expiry": now + timedelta(minutes=3),
        "assignments": [{"owner": name, "slot": name} for name in people],
    }))
    # 98 pairs and one triple. p199 can replace p196 in the triple.
    targets = [[people[i ^ 1]] for i in range(196)] + [
        ["p197"], ["p198"], ["p196", "p199"], ["p197"],
    ]
    for owner, slots in zip(people, targets):
        save_preferences(rid, Choices(accepts=slots, ranks={s: n+1 for n, s in enumerate(slots)}), owner)
    with engine.begin() as c:
        c.execute(text("UPDATE rounds SET request_cutoff=now(), proposal_expiry=now()+interval '60 seconds'"))
    frozen = plan(rid, "club")
    assert sum(map(len, frozen.slot_cycles)) == frozen.upper_bound == 199
    publish(rid, Version(version=frozen.version), "club")
    join(rid, "p199")
    return rid, people


@pytest.mark.anyio
async def test_crash_mid_vote_and_replace(isolated_rounds, monkeypatch):
    engine = isolated_rounds
    monkeypatch.setenv("SESSION_SECRET", secrets.token_hex(32))
    rid, people = full_round(engine)
    with engine.begin() as c:
        offers = dict(c.execute(text("SELECT owner, proposal_id FROM proposal_members")).tuples().all())
        # A test-only gate makes killing the server during an uncommitted vote deterministic.
        c.execute(text("""
            CREATE FUNCTION pause_vote() RETURNS trigger LANGUAGE plpgsql AS $$
            BEGIN
                IF NEW.owner='p002' THEN PERFORM pg_advisory_xact_lock(812301); END IF;
                RETURN NEW;
            END $$"""))
        c.execute(text("CREATE TRIGGER pause_vote AFTER INSERT ON votes FOR EACH ROW EXECUTE FUNCTION pause_vote()"))

    async def cast(client, owner, pid, choice="accept"):
        return await client.post(f"/proposals/{pid}/votes", json={"decision": choice}, headers={"Cookie": cookie(owner)})

    async with server() as (client, proc):
        # Keep two acceptances on the old triple to verify that they never transfer.
        for name in people[197:199]:
            assert (await cast(client, name, offers[name])).status_code == 204
        with engine.begin() as gate:
            gate.execute(text("SELECT pg_advisory_xact_lock(812301)"))
            burst = asyncio.gather(*(cast(client, name, offers[name]) for name in people[:196]),
                                   cast(client, "p196", offers["p196"], "decline"), return_exceptions=True)
            async with asyncio.timeout(12):
                while not gate.scalar(text("""
                    SELECT EXISTS(SELECT FROM pg_locks WHERE locktype='advisory' AND objid=812301 AND NOT granted)
                       AND EXISTS(SELECT FROM proposals WHERE state='confirmed')
                """)):
                    await asyncio.sleep(.01)
            proc.kill()
            proc.wait(timeout=5)
        responses = await burst
        assert any(isinstance(result, httpx.TransportError) for result in responses)
    async with server() as (client, _):
        # Retry ambiguous outcomes, including commits whose HTTP reply was lost.
        answers = await asyncio.gather(*(cast(client, name, offers[name]) for name in people[:196]),
                                       cast(client, "p196", offers["p196"], "decline"))
        assert all(r.status_code == 204 for r in answers), [r.text for r in answers if r.status_code != 204][:3]
        with engine.connect() as c:
            new = c.scalar(text("SELECT id FROM proposals WHERE replaces IS NOT NULL"))
            assert new and not c.scalar(text("SELECT count(*) FROM votes WHERE proposal_id=:id"), {"id": new})
        for owner in people[197:]:
            assert (await cast(client, owner, new)).status_code == 204
    with engine.connect() as c:
        actual = dict(c.execute(text("SELECT owner, slot FROM assignments")).tuples().all())
        expected = {name: people[i ^ 1] for i, name in enumerate(people[:196])}
        expected.update(p196="p196", p197="p198", p198="p199", p199="p197")
        assert actual == expected and sorted(actual.values()) == people
        assert c.scalar(text("SELECT count(*) FROM votes")) == 202
        assert c.scalar(text("SELECT count(*) FROM proposals WHERE state='confirmed'")) == 99
        assert c.scalar(text("SELECT count(*) FROM proposals WHERE state='declined'")) == 1
        assert c.scalar(text("SELECT count(*) FROM waitlist")) == 0
        assert c.scalar(text("SELECT max(voted_at) < (SELECT proposal_expiry FROM rounds) FROM votes"))
        print("200 voters, 202 durable votes, 99 confirmed groups, one replacement, 200 distinct slots")


@pytest.mark.parametrize("scheduled", [False, True])
def test_solve_does_not_lock_round_or_save_stale_work(isolated_rounds, monkeypatch, scheduled):
    from fastapi import HTTPException
    from backend.app import jobs, publication

    engine = isolated_rounds
    now = datetime.now(timezone.utc)
    rid = import_roster(engine, Roster.model_validate({
        "organizer": "club", "time_zone": "UTC", "request_cutoff": now + timedelta(minutes=2),
        "proposal_expiry": now + timedelta(minutes=3),
        "assignments": [{"owner": str(i), "slot": str(i)} for i in range(200)],
    }))
    if scheduled:
        jobs.schedule_preview(rid, jobs.Request(version=0, enabled=True), "club")
    with engine.begin() as c:
        c.execute(text("UPDATE rounds SET request_cutoff=now()"))
        c.execute(text("UPDATE preview_jobs SET run_at=now()"))
    original = publication.match_round

    def during_solve(*args):
        with engine.begin() as c:
            c.execute(text("SELECT id FROM rounds FOR UPDATE NOWAIT"))
            if scheduled:
                c.execute(text("UPDATE preview_jobs SET state='cancelled', generation=generation+1"))
            else:
                c.execute(text("UPDATE rounds SET snapshot_version=snapshot_version+1"))
        return original(*args)

    monkeypatch.setattr(publication, "match_round", during_solve)
    if scheduled:
        assert not jobs.run_one(engine)
    else:
        with pytest.raises(HTTPException) as error:
            plan(rid, "club")
        assert error.value.status_code == 409
    with engine.connect() as c:
        assert c.scalar(text("SELECT phase='open' AND frozen_plan IS NULL FROM rounds"))
        if scheduled:
            assert c.scalar(text("SELECT state FROM preview_jobs")) == "cancelled"
