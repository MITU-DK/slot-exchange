from uuid import UUID

from backend.app.expiry import BATCH_SIZE, EXPIRE_BATCH, sweep


def test_worker_expires_once_and_preserves_assignments(offers):
    pid = UUID(int=101)
    offers(f"SELECT cast_vote('{pid}', 'A', 'accept');")
    offers("UPDATE proposals SET expires_at = now() WHERE cycle_number = 1;")
    assert 'expired_count = "1"' in offers(EXPIRE_BATCH)
    assert 'expired_count = "0"' in offers(EXPIRE_BATCH)
    assert 'result = "closed"' in offers(f"SELECT cast_vote('{pid}', 'C', 'accept') AS result;")
    states = offers("SELECT string_agg(state, ',' ORDER BY cycle_number) AS states FROM proposals;")
    assert 'states = "expired,pending"' in states
    assert 'count = "1"' in offers("SELECT count(*) FROM votes;")
    saved = offers("SELECT string_agg(owner || slot, ',' ORDER BY owner) AS saved FROM assignments;")
    assert 'saved = "AS1,BS2,CS3,DS4,ES5,FS6"' in saved


def test_worker_leaves_confirmed_and_declined_exchanges_alone(offers):
    for owner in ("A", "C", "D"):
        offers(f"SELECT cast_vote('{UUID(int=101)}', '{owner}', 'accept');")
    offers(f"SELECT cast_vote('{UUID(int=102)}', 'B', 'decline');")
    offers("UPDATE proposals SET expires_at = now();")
    assert 'expired_count = "0"' in offers(EXPIRE_BATCH)
    states = offers("SELECT string_agg(state, ',' ORDER BY cycle_number) AS states FROM proposals;")
    assert 'states = "confirmed,declined"' in states
    saved = offers("SELECT string_agg(owner || slot, ',' ORDER BY owner) AS saved FROM assignments;")
    assert 'saved = "AS3,BS2,CS4,DS1,ES5,FS6"' in saved


def test_sweep_drains_backlog_and_retries_rolled_back_work(round_db):
    size = BATCH_SIZE * 2 + 5
    round_db(f"""
        INSERT INTO proposals (round_id, snapshot_version, cycle_number, expires_at)
        SELECT id, 1, i, now() - i * interval '1 minute'
        FROM rounds CROSS JOIN generate_series(1, {size}) i;
    """)
    assert f'expired_count = "{BATCH_SIZE}"' in round_db(f"BEGIN; {EXPIRE_BATCH} ROLLBACK;")
    batches = []

    def run_batch():
        result = round_db(EXPIRE_BATCH)
        count = int(result.split('expired_count = "')[1].split('"')[0])
        batches.append(count)
        return count

    assert sweep(run_batch) == size
    assert sweep(run_batch) == 0
    assert batches == [BATCH_SIZE, BATCH_SIZE, 5, 0]
    assert f'count = "{size}"' in round_db("SELECT count(*) FROM proposals WHERE state = 'expired';")


def test_heartbeat_only_follows_successful_sweep(tmp_path, monkeypatch):
    from unittest.mock import Mock

    import pytest
    from sqlalchemy.exc import OperationalError

    from backend.app import expiry

    heartbeat = tmp_path / "heartbeat"
    monkeypatch.setenv("WORKER_HEARTBEAT", str(heartbeat))
    monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg://db/slots")
    monkeypatch.setattr("sys.argv", ["expiry"])
    monkeypatch.setattr(expiry, "create_engine", Mock())
    monkeypatch.setattr(expiry, "sweep", Mock(side_effect=[OperationalError("", {}, Exception()), 0]))
    observed = []

    def after_sweep(seconds):
        observed.append(heartbeat.exists())
        if len(observed) == 2:
            raise StopIteration

    monkeypatch.setattr(expiry, "sleep", after_sweep)
    with pytest.raises(StopIteration):
        expiry.main()
    assert observed == [False, True]
