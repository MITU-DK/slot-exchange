"""Run against a disposable PostgreSQL database via TEST_DATABASE_URL (libpq DSN)."""

import os
from concurrent.futures import ThreadPoolExecutor
from io import StringIO
from time import monotonic, sleep
from uuid import uuid4

import psycopg
import pytest
from alembic import command
from alembic.config import Config

from backend.app.expiry import EXPIRE_BATCH

pytestmark = pytest.mark.skipif(
    not os.getenv("TEST_DATABASE_URL"), reason="Requires a disposable PostgreSQL server"
)


@pytest.fixture
def proposal():
    dsn = os.environ["TEST_DATABASE_URL"]
    schema = "test_votes_" + uuid4().hex
    migration = StringIO()
    command.upgrade(Config("alembic.ini", output_buffer=migration), "head", sql=True)
    with psycopg.connect(dsn, autocommit=True) as first, psycopg.connect(dsn, autocommit=True) as second:
        first.execute(f"CREATE SCHEMA {schema}")
        try:
            for conn in (first, second):
                conn.execute(f"SET search_path TO {schema}")
                conn.execute("SET statement_timeout = '10s'")
            first.execute(migration.getvalue())
            rid, pid = uuid4(), uuid4()
            first.execute("""
                INSERT INTO rounds (id, organizer, time_zone, request_cutoff, proposal_expiry,
                                    phase, snapshot_version)
                VALUES (%s, 'club', 'UTC', now(), now() + interval '1 hour', 'published', 1)
            """, (rid,))
            first.execute("""
                INSERT INTO proposals (id, round_id, snapshot_version, cycle_number, expires_at)
                VALUES (%s, %s, 1, 1, now() + interval '1 hour')
            """, (pid, rid))
            for slot in ("S1", "S2", "S3"):
                first.execute("INSERT INTO slots VALUES (%s, %s)", (rid, slot))
            for owner, slot, target in [("A", "S1", "S2"), ("B", "S2", "S3"), ("C", "S3", "S1")]:
                first.execute("INSERT INTO assignments VALUES (%s,%s,%s)", (rid, owner, slot))
                first.execute("INSERT INTO proposal_members VALUES (%s,%s,%s,%s,%s)",
                              (rid, pid, owner, slot, target))

            yield first, second, pid
        finally:
            first.rollback()
            first.execute(f"DROP SCHEMA {schema} CASCADE")


def accept(conn, pid, owner):
    return conn.execute("SELECT cast_vote(%s,%s,'accept')", (pid, owner)).fetchone()[0]


def wait_for_block(first, second_pid):
    deadline = monotonic() + 5
    while not first.execute(
        "SELECT pg_backend_pid() = ANY(pg_blocking_pids(%s))", (second_pid,)
    ).fetchone()[0]:
        assert monotonic() < deadline, "Final voter never waited on the proposal lock"
        sleep(0.01)


def assert_confirmed(conn):
    assert conn.execute("SELECT state FROM proposals").fetchone() == ("confirmed",)
    assert conn.execute("SELECT count(*) FROM votes").fetchone() == (3,)
    assert conn.execute("SELECT owner, slot FROM assignments ORDER BY owner").fetchall() == [
        ("A", "S2"), ("B", "S3"), ("C", "S1")
    ]


def test_last_two_members_vote_concurrently(proposal):
    first, second, pid = proposal
    assert accept(first, pid, "A") == "recorded"
    with ThreadPoolExecutor(max_workers=1) as pool:
        with first.transaction():
            assert accept(first, pid, "B") == "recorded"
            second_pid = second.info.backend_pid
            pending = pool.submit(accept, second, pid, "C")
            wait_for_block(first, second_pid)
        assert pending.result(timeout=10) == "recorded"
    assert accept(second, pid, "C") == "repeat"
    assert_confirmed(first)


def test_expiry_holds_lock_before_last_vote(proposal):
    worker, voter, pid = proposal
    for owner in ("A", "B"):
        assert accept(voter, pid, owner) == "recorded"
    worker.execute("UPDATE proposals SET expires_at = clock_timestamp()")
    with ThreadPoolExecutor(max_workers=1) as pool:
        with worker.transaction():
            assert worker.execute(EXPIRE_BATCH).fetchone() == (1,)
            voter_pid = voter.info.backend_pid
            pending = pool.submit(accept, voter, pid, "C")
            wait_for_block(worker, voter_pid)
        assert pending.result(timeout=10) == "closed"
    assert worker.execute(EXPIRE_BATCH).fetchone() == (0,)
    assert worker.execute("SELECT state FROM proposals").fetchone() == ("expired",)
    assert worker.execute("SELECT count(*) FROM votes").fetchone() == (2,)
    assert worker.execute("SELECT owner, slot FROM assignments ORDER BY owner").fetchall() == [
        ("A", "S1"), ("B", "S2"), ("C", "S3")
    ]


def test_worker_skips_uncommitted_timely_confirmation(proposal):
    voter, worker, pid = proposal
    for owner in ("A", "B"):
        assert accept(voter, pid, owner) == "recorded"
    voter.execute("UPDATE proposals SET expires_at = clock_timestamp() + interval '2 seconds'")
    with voter.transaction():
        assert accept(voter, pid, "C") == "recorded"
        # Cross the deadline while the final vote still owns the proposal lock.
        worker.execute("SELECT pg_sleep_until(expires_at) FROM proposals")
        assert worker.execute(EXPIRE_BATCH).fetchone() == (0,)
    assert worker.execute(EXPIRE_BATCH).fetchone() == (0,)
    assert_confirmed(worker)


@pytest.mark.parametrize(("decision", "result"), [("accept", "repeat"), ("decline", "conflict")])
def test_two_tabs_submit_the_final_vote(proposal, decision, result):
    first, second, pid = proposal
    for actor in ("A", "B"):
        assert accept(first, pid, actor) == "recorded"

    def submit():
        return second.execute("SELECT cast_vote(%s,'C',%s)", (pid, decision)).fetchone()[0]

    second_pid = second.info.backend_pid
    with ThreadPoolExecutor(max_workers=1) as pool:
        with first.transaction():
            assert accept(first, pid, "C") == "recorded"
            pending = pool.submit(submit)
            wait_for_block(first, second_pid)
        assert pending.result(timeout=10) == result
    assert_confirmed(second)


def test_retry_takes_over_after_final_vote_rolls_back(proposal):
    first, second, pid = proposal
    for actor in ("A", "B"):
        assert accept(first, pid, actor) == "recorded"
    second_pid = second.info.backend_pid
    with ThreadPoolExecutor(max_workers=1) as pool:
        with first.transaction(force_rollback=True):
            assert accept(first, pid, "C") == "recorded"
            assert_confirmed(first)
            # Another session still sees the original roster until commit.
            assert second.execute("SELECT slot FROM assignments ORDER BY owner").fetchall() == [
                ("S1",), ("S2",), ("S3",)
            ]
            pending = pool.submit(accept, second, pid, "C")
            wait_for_block(first, second_pid)
        assert pending.result(timeout=10) == "recorded"
    assert_confirmed(first)
