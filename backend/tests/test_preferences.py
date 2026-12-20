from datetime import datetime, timedelta, timezone
from io import StringIO
from uuid import UUID

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy.dialects import postgresql

from backend.app.preferences import ADD, CLEAR, LOCK, PERSONAL, editable


@pytest.mark.parametrize(("offset", "phase", "allowed"), [
    (-1, "open", True),
    (0, "open", False),
    (1, "open", False),
    (-1, "frozen", False),
    (-1, "published", False),
])
def test_cutoff(offset: int, phase: str, allowed: bool) -> None:
    cutoff = datetime(2030, 1, 1, tzinfo=timezone.utc)
    assert editable({
        "phase": phase, "request_cutoff": cutoff,
        "checked_at": cutoff + timedelta(microseconds=offset),
    }) is allowed


def test_database_isolates_preferences_and_opt_out(postgres) -> None:
    output = StringIO()
    command.upgrade(Config("alembic.ini", output_buffer=output), "0001_roster:head", sql=True)
    postgres(output.getvalue())
    rid = UUID(int=1)
    postgres(f"""
        INSERT INTO rounds (id, organizer, time_zone, request_cutoff, proposal_expiry) VALUES ('{rid}', 'organizer', 'UTC', now(), now() + interval '1 day');
        INSERT INTO slots VALUES ('{rid}', 'S1'), ('{rid}', 'S2'), ('{rid}', 'S3');
        INSERT INTO assignments VALUES ('{rid}', 'A', 'S1'), ('{rid}', 'B', 'S2'), ('{rid}', 'C', 'S3');
    """)

    def sql(statement, owner: str, **values) -> str:
        bound = statement.bindparams(rid=rid, owner=owner, **values)
        return str(bound.compile(
            dialect=postgresql.dialect(paramstyle="named"), compile_kwargs={"literal_binds": True}
        )).strip() + ";"

    postgres(sql(ADD, "A", slot="S2"))
    postgres(sql(ADD, "B", slot="S3"))
    assert 'accepts = "{S2}"' in postgres(sql(PERSONAL, "A"))
    assert 'accepts = "' not in postgres(sql(PERSONAL, "organizer"))
    assert 'id = "' not in postgres(sql(LOCK, "outsider"))
    postgres(sql(ADD, "A", slot="S2"), "preferences_pkey")
    postgres(sql(ADD, "A", slot="unknown"), "foreign key")
    postgres(sql(CLEAR, "A"))
    assert 'accepts = "{}"' in postgres(sql(PERSONAL, "A"))
    assert 'accepts = "{S3}"' in postgres(sql(PERSONAL, "B"))


def test_account_rounds_are_private_even_for_organizers(round_db):
    from backend.app.preferences import MY_ROUNDS

    def index(owner):
        statement = MY_ROUNDS.bindparams(owner=owner)
        return round_db(str(statement.compile(compile_kwargs={"literal_binds": True})) + ";")

    round_db(f"""
        UPDATE slots SET session_name='Lab' WHERE slot IN ('S2','S3');
        INSERT INTO preferences (round_id, owner, slot) VALUES
            ('{UUID(int=42)}','A','S2'), ('{UUID(int=42)}','A','S3');
    """)
    assert 'choice_count = "1"' in index("A")
    assert 'choice_count = "0"' in index("B")
    assert 'choice_count = "0"' in index("club")
    assert 'id = "' not in index("unassigned")
    assert 'slot = "S1"' in index("A")
    assert 'phase = "closed"' in index("A")
    assert 'slot = "S' not in index("club")
    assert 'organizing = "t"' in index("club")
    round_db("UPDATE rounds SET organizer = 'B';")
    both = index("B")
    assert both.count('id = "') == 1
    assert 'slot = "S2"' in both and 'organizing = "t"' in both


def test_history_includes_only_personal_exchanges(offers):
    import json
    from backend.app.preferences import MY_ROUNDS

    def record(owner):
        query = MY_ROUNDS.bindparams(owner=owner).compile(compile_kwargs={"literal_binds": True})
        result = offers(f"SELECT row_to_json(r) AS data FROM ({query}) r;")
        return json.loads(result.split('data = "', 1)[1].split('"\t', 1)[0])

    offers(f"SELECT cast_vote('{UUID(int=101)}','A','accept');")
    assert record("club")["exchange"] is None
    assert record("A")["exchange"]["decision"] == "accept"
    assert record("C")["exchange"]["decision"] is None
    for actor in ("C", "D"):
        offers(f"SELECT cast_vote('{UUID(int=101)}','{actor}','accept');")
    row = record("A")
    assert row["slot"] == "S3"
    assert row["exchange"]["original"] == "S1"
    assert row["exchange"]["offered"] == "S3"
    assert row["exchange"]["state"] == "confirmed"
    assert row["exchange"]["voted_at"]
