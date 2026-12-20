import json
from io import StringIO
from pathlib import Path
from uuid import UUID

import pytest
from alembic import command
from alembic.config import Config
from pydantic import ValidationError
from sqlalchemy.dialects import postgresql

from backend.app.roster import Roster, import_statement


@pytest.fixture
def sample() -> dict:
    return json.loads(Path("examples/roster.json").read_text())


@pytest.mark.parametrize("field", ["slot", "owner"])
def test_identifies_duplicate_row(sample: dict, field: str) -> None:
    sample["assignments"][1][field] = sample["assignments"][0][field]
    with pytest.raises(ValidationError, match=f"Row 2: duplicate {field}"):
        Roster.model_validate(sample)


@pytest.mark.parametrize("changes", [
    {"title": " "},
    {"activity_type": "unsupported"},
    {"venue": "x" * 121},
    {"instructions": "x" * 601},
    {"assignments": [{"owner": str(i), "slot": str(i)} for i in range(201)]},
    {"assignments": [{"owner": "A", "slot": "S1"}]},
    {"assignments": []},
    {"assignments": [{"owner": "A", "slot": " "}]},
    {"assignments": [{"owner": "A", "slot": "S1", "accepts": ["S2"]}]},
    {"time_zone": "Unknown/Zone"},
    {"request_cutoff": "2030-01-01T00:00:00"},
    {"proposal_expiry": "2030-01-01T09:00:00Z"},
])
def test_invalid_roster(sample: dict, changes: dict) -> None:
    with pytest.raises(ValidationError):
        Roster.model_validate(sample | changes)


def render_import(roster: Roster) -> str:
    # Only render synthetic fixtures. The application passes bound parameters.
    return str(import_statement(roster).compile(
        dialect=postgresql.dialect(paramstyle="named"), compile_kwargs={"literal_binds": True}
    )) + ";"


def test_import_is_atomic_and_survives_restart(postgres, sample: dict) -> None:
    output = StringIO()
    command.upgrade(Config("alembic.ini", output_buffer=output), "0001_roster:head", sql=True)
    postgres(output.getvalue())
    sample["title"] = "Placement day"
    roster = Roster.model_validate(sample)
    # Bypass Python validation to exercise rollback inside the database.
    roster.assignments[-1].slot = "S1"
    postgres(render_import(roster), "slots_pkey")
    counts = """
        SELECT (SELECT count(*) FROM rounds) || '/' ||
               (SELECT count(*) FROM slots) || '/' ||
               (SELECT count(*) FROM assignments) AS counts;
    """
    assert 'counts = "0/0/0"' in postgres(counts)

    roster = Roster.model_validate(sample)
    roster.assignments[-1].owner = "A"
    postgres(render_import(roster), "assignments_pkey")
    assert 'counts = "0/0/0"' in postgres(counts)

    postgres(render_import(Roster.model_validate(sample)))
    assert 'counts = "1/6/6"' in postgres(counts)
    assert 'title = "Placement day"' in postgres("SELECT title FROM rounds;")
    saved = postgres("SELECT string_agg(owner || slot, ',' ORDER BY owner) AS roster FROM assignments;")
    assert 'roster = "AS1,BS2,CS3,DS4,ES5,FS6"' in saved

    postgres("INSERT INTO assignments SELECT id, 'G', 'S1' FROM rounds;", "one_owner_per_slot")
    postgres("UPDATE assignments SET owner = 'A' WHERE owner = 'B';", "assignments_pkey")
    postgres("UPDATE assignments SET slot = 'S9' WHERE owner = 'A';", "foreign key")
    assert 'counts = "1/6/6"' in postgres(counts)

    # The same owner and slot IDs are valid in a different round.
    postgres(render_import(Roster.model_validate(sample)))
    assert 'counts = "2/12/12"' in postgres(counts)

    output = StringIO()
    command.downgrade(Config("alembic.ini", output_buffer=output), "head:base", sql=True)
    postgres(output.getvalue())
    assert 'removed = "t"' in postgres("SELECT to_regclass('rounds') IS NULL AS removed;")


def test_campus_details_survive_import_and_existing_rounds_upgrade(postgres, sample):
    from backend.app.live import STATUS
    from backend.app.preferences import MY_ROUNDS, PERSONAL

    def upgrade(revisions):
        output = StringIO()
        command.upgrade(Config("alembic.ini", output_buffer=output), revisions, sql=True)
        postgres(output.getvalue())

    upgrade("0001_roster:0009_cancel_round")
    postgres("""
        INSERT INTO rounds (organizer, time_zone, request_cutoff, proposal_expiry)
        VALUES ('legacy', 'UTC', now(), now() + interval '1 hour');
    """)
    upgrade("0009_cancel_round:head")
    assert 'activity_type = "interview"' in postgres("SELECT activity_type FROM rounds;")
    roster = Roster.model_validate(sample | {
        "activity_type": "viva", "venue": "  Room 201 ", "instructions": "Bring your project."
    })
    postgres(render_import(roster))
    saved = postgres("SELECT id FROM rounds WHERE activity_type = 'viva';")
    rid = UUID(saved.split('id = "', 1)[1].split('"', 1)[0])
    for statement, owner in [(MY_ROUNDS, "A"), (PERSONAL, "A"), (STATUS, roster.organizer)]:
        params = {"owner": owner}
        if statement is not MY_ROUNDS:
            params["rid"] = rid
        query = statement.bindparams(**params).compile(compile_kwargs={"literal_binds": True})
        result = postgres(str(query) + ";")
        assert 'activity_type = "viva"' in result
        assert 'venue = "Room 201"' in result
        assert 'instructions = "Bring your project."' in result


@pytest.mark.parametrize(("start", "end"), [
    ("2030-01-01T12:00Z", None),
    (None, "2030-01-01T12:00Z"),
    ("2030-01-01T12:00", "2030-01-01T13:00Z"),
    ("2030-01-01T12:00Z", "2030-01-01T17:30+05:30"),
    ("2030-01-01T09:45Z", "2030-01-01T11:00Z"),
])
def test_slot_time_validation(sample, start, end):
    sample["assignments"][0].update(starts_at=start, ends_at=end)
    with pytest.raises(ValidationError):
        Roster.model_validate(sample)


def test_slot_intervals_preserve_instants_and_allow_adjacency(postgres, sample):
    output = StringIO()
    command.upgrade(Config("alembic.ini", output_buffer=output), "0001_roster:head", sql=True)
    postgres(output.getvalue())
    for row, start, end in zip(sample["assignments"], ["15:30", "16:00", "16:15"], ["16:00", "16:30", "16:45"]):
        row.update(starts_at=f"2030-01-01T{start}+05:30", ends_at=f"2030-01-01T{end}+05:30")
    postgres(render_import(Roster.model_validate(sample)))
    result = postgres("""
        SELECT starts_at = '2030-01-01T10:00Z' AS normalized FROM slots WHERE slot = 'S1';
        SELECT count(*) AS overlaps FROM slots a JOIN slots b ON a.slot < b.slot
        WHERE a.starts_at < b.ends_at AND b.starts_at < a.ends_at;
    """)
    assert 'normalized = "t"' in result
    assert 'overlaps = "1"' in result
    postgres("UPDATE slots SET ends_at = starts_at WHERE slot = 'S1';", "slot_interval")


def test_session_seats_need_consistent_timing(sample):
    for row in sample["assignments"]:
        row["session_name"] = "Morning"
    Roster.model_validate(sample)
    sample["assignments"][1].update(starts_at="2030-01-02T10:00Z", ends_at="2030-01-02T11:00Z")
    with pytest.raises(ValidationError, match="share its name and times"):
        Roster.model_validate(sample)


def test_import_recurring_lab_checks_later_dates(round_db, sample):
    sample.update(activity_type="lab", weekly={"weeks": 3, "holidays": ["2030-01-09"]})
    for row in sample["assignments"]:
        row.update(starts_at="2030-01-02T10:00Z", ends_at="2030-01-02T11:00Z")
    round_db(render_import(Roster.model_validate(sample)))
    assert 'meetings = "12"' in round_db("SELECT count(*) AS meetings FROM scheduled_meetings;")
    for day, expected in [(9, "f"), (16, "t")]:
        result = round_db(f"""
            UPDATE slots SET starts_at = '2030-01-{day:02}T10:30Z', ends_at = '2030-01-{day:02}T11:30Z'
            WHERE round_id = '{UUID(int=42)}' AND slot = 'S2';
            SELECT slot_conflicts('{UUID(int=42)}', 'A', 'S2') AS blocked;
        """)
        assert f'blocked = "{expected}"' in result
