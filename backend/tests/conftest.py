import json
import os
import shutil
import subprocess
from collections.abc import AsyncIterator
from io import StringIO
from pathlib import Path
from uuid import UUID

import pytest
from alembic import command
from alembic.config import Config
from httpx import ASGITransport, AsyncClient

from backend.app.main import app
from backend.app.rounds import Participant


@pytest.fixture
def participants() -> list[Participant]:
    sample = Path(__file__).resolve().parents[2] / "examples" / "round.json"
    return json.loads(sample.read_text(encoding="utf-8"))["participants"]


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


@pytest.fixture
async def client() -> AsyncIterator[AsyncClient]:
    async with AsyncClient(transport=ASGITransport(app=app), base_url="https://test") as api:
        yield api


@pytest.fixture
def pg_bin() -> Path:
    if "PG_BIN" in os.environ:
        binaries = Path(os.environ["PG_BIN"])
    elif initdb := shutil.which("initdb"):
        binaries = Path(initdb).parent
    else:
        # A Python environment may include a client-only pg_config.
        config = shutil.which("pg_config", path=os.defpath) or shutil.which("pg_config")
        if not config:
            pytest.fail("Set PG_BIN to the PostgreSQL server binary directory")
        binaries = Path(subprocess.check_output([config, "--bindir"], text=True).strip())
    if not (binaries / "initdb").is_file():
        pytest.fail("Set PG_BIN to the directory containing initdb and postgres")

    return binaries


@pytest.fixture
def postgres(tmp_path: Path, pg_bin: Path):
    """Each call starts and shuts down a real, disposable PostgreSQL backend."""
    data = tmp_path / "data"
    subprocess.run(
        [pg_bin / "initdb", "-D", data, "--no-locale", "-E", "UTF8", "--auth=reject"],
        check=True,
    )

    def execute(sql: str, expected_error: str | None = None) -> str:
        result = subprocess.run(
            [pg_bin / "postgres", "--single", "-j", "-D", data, "postgres"],
            input=sql.strip() + "\n\n", text=True, capture_output=True, check=True,
        )
        errors = [line for line in result.stderr.splitlines() if "ERROR:" in line]
        if expected_error:
            assert len(errors) == 1 and expected_error in errors[0], result.stderr
        else:
            assert not errors, result.stderr
        return result.stdout

    output = StringIO()
    command.upgrade(Config("alembic.ini", output_buffer=output), "0001_roster", sql=True)
    execute(output.getvalue())
    return execute


@pytest.fixture
def round_db(postgres):
    rid = UUID(int=42)
    output = StringIO()
    command.upgrade(Config("alembic.ini", output_buffer=output), "0001_roster:head", sql=True)
    postgres(output.getvalue())
    postgres(f"""
        INSERT INTO rounds (id, organizer, time_zone, request_cutoff, proposal_expiry)
        VALUES ('{rid}', 'club', 'UTC', now() - interval '1 hour', now() + interval '1 hour');
        INSERT INTO slots SELECT '{rid}', 'S'||i FROM generate_series(1,6) i;
        INSERT INTO assignments SELECT '{rid}', chr(64+i), 'S'||i FROM generate_series(1,6) i;
    """)
    return postgres


@pytest.fixture
def offers(round_db):
    round_db(f"""
        INSERT INTO proposals (id, round_id, snapshot_version, cycle_number, expires_at)
        SELECT '{UUID(int=101)}'::uuid, id, 1, 1, proposal_expiry FROM rounds
        UNION ALL SELECT '{UUID(int=102)}', id, 1, 2, proposal_expiry FROM rounds;
        INSERT INTO proposal_members
        SELECT round_id, id, actor, original, offered FROM proposals JOIN
            (VALUES (1,'A','S1','S3'), (1,'C','S3','S4'), (1,'D','S4','S1'),
                    (2,'B','S2','S5'), (2,'E','S5','S6'), (2,'F','S6','S2'))
            AS members(n, actor, original, offered) ON n = cycle_number;
        UPDATE rounds SET phase = 'published', snapshot_version = 1;
    """)
    return round_db
