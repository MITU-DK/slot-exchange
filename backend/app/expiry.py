"""Expire overdue proposals without waiting for votes in progress."""

import argparse
import logging
import os
from collections.abc import Callable
from pathlib import Path
from time import sleep

from sqlalchemy import create_engine
from sqlalchemy.exc import OperationalError

from .jobs import run_due
from .notifications import deliver

BATCH_SIZE = 100
EXPIRE_BATCH = f"""
    WITH due AS (
        SELECT id FROM proposals
        WHERE state = 'pending' AND expires_at <= statement_timestamp()
        ORDER BY expires_at, id
        LIMIT {BATCH_SIZE}
        FOR UPDATE SKIP LOCKED
    ), expired AS (
        UPDATE proposals p SET state = 'expired'
        FROM due WHERE p.id = due.id AND p.state = 'pending'
        RETURNING p.id
    )
    SELECT count(*) AS expired_count FROM expired;
"""


def sweep(run_batch: Callable[[], int]) -> int:
    total = 0
    while True:
        count = run_batch()
        total += count
        if count < BATCH_SIZE:
            return total


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--once", action="store_true", help="Run one sweep and exit")
    args = parser.parse_args()
    if not os.getenv("DATABASE_URL"):
        parser.error("Set DATABASE_URL to a postgresql+psycopg URL")
    engine = create_engine(os.environ["DATABASE_URL"], hide_parameters=True, pool_pre_ping=True)
    logging.basicConfig(level=logging.INFO)

    def run_batch() -> int:
        # Release each batch's locks before starting another or going idle.
        with engine.begin() as connection:
            return connection.exec_driver_sql(EXPIRE_BATCH).scalar_one()

    try:
        while True:
            try:
                count = sweep(run_batch)
                if not args.once and os.getenv("INBOX_UPDATES") == "1":
                    with engine.begin() as conn:
                        deliver(conn)
                if not args.once and os.getenv("PREVIEW_JOBS") == "1":
                    run_due(engine)
                if not args.once and os.getenv("WORKER_HEARTBEAT"):
                    Path(os.environ["WORKER_HEARTBEAT"]).touch()
                if count or args.once:
                    logging.info("Expired %d proposals", count)
            except OperationalError:
                if args.once:
                    parser.exit(1, "Expiry sweep failed to reach PostgreSQL\n")
                logging.warning("PostgreSQL unavailable. Retrying in five seconds.")
            if args.once:
                return
            sleep(5)
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
