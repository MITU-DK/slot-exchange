"""Kill only a disposable single-user PostgreSQL process at the commit boundary."""

import subprocess
from pathlib import Path
from time import monotonic, sleep
from uuid import UUID

import pytest


@pytest.mark.parametrize("committed", [False, True], ids=["before_commit", "after_commit"])
def test_final_vote_crash_recovery(offers, tmp_path: Path, pg_bin: Path, committed: bool):
    pid = UUID(int=101)
    for owner in ("A", "C"):
        offers(f"SELECT cast_vote('{pid}', '{owner}', 'accept');")
    final = f"SELECT cast_vote('{pid}', 'D', 'accept') AS result;"
    marker = tmp_path / "observed-state"
    log = tmp_path / "postgres.log"
    command = [pg_bin / "postgres", "--single", "-j", "-D", tmp_path / "data", "postgres"]
    with log.open("w") as output, subprocess.Popen(
        command, stdin=subprocess.PIPE, stdout=output, stderr=output, text=True
    ) as process:
        try:
            # Keep stdin open. EOF would perform an orderly shutdown and rollback.
            process.stdin.write(f"BEGIN; {final}\n\n")
            if committed:
                process.stdin.write("COMMIT;\n\n")
            # COPY signals that PostgreSQL reached the requested point, independent of CPU speed.
            process.stdin.write(f"COPY (SELECT state FROM proposals WHERE id = '{pid}') "
                                f"TO '{marker}';\n\n")
            process.stdin.flush()
            deadline = monotonic() + 10
            while not marker.exists() or marker.read_text().strip() != "confirmed":
                if process.poll() is not None or monotonic() >= deadline:
                    pytest.fail(log.read_text()[-1500:])
                sleep(0.01)
        finally:
            process.kill()
            process.wait(timeout=10)

    def verify(done: bool) -> None:
        expected = "AS3,BS2,CS4,DS1,ES5,FS6" if done else "AS1,BS2,CS3,DS4,ES5,FS6"
        rows = offers("SELECT string_agg(owner || slot, ',' ORDER BY owner) AS roster FROM assignments;")
        assert f'roster = "{expected}"' in rows
        assert f'count = "{3 if done else 2}"' in offers("SELECT count(*) FROM votes;")
        notices = offers("SELECT count(*) FROM round_activity WHERE kind = 'confirmed';")
        assert f'count = "{3 if done else 0}"' in notices

    verify(committed)
    result = "repeat" if committed else "recorded"
    assert f'result = "{result}"' in offers(final)
    verify(True)
