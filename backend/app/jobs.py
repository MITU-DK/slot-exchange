"""Versioned preview work. The job and frozen plan commit together."""
import logging
from time import monotonic
from uuid import UUID

from fastapi import APIRouter, HTTPException
from sqlalchemy import Engine, text
from sqlalchemy.exc import SQLAlchemyError

from .preferences import User, database
from .publication import Version, prepare

router = APIRouter(prefix="/rounds")


class Request(Version):
    generation: int = 0
    enabled: bool


@router.put("/{round_id}/preview-job", status_code=204)
def schedule_preview(round_id: UUID, body: Request, owner: User) -> None:
    args = {"rid": round_id, "owner": owner, "version": body.version,
            "state": "queued" if body.enabled else "cancelled", "generation": body.generation}
    with database().begin() as conn:
        current = conn.execute(text("""
            SELECT phase, snapshot_version, proposal_expiry > clock_timestamp() AS available
            FROM rounds r WHERE id=:rid AND round_staff(r,:owner)='owner' FOR UPDATE
        """), args).mappings().one_or_none()
        if current is None:
            raise HTTPException(403, "Only the organizer can schedule a preview")
        if current["phase"] != "open" or current["snapshot_version"] != body.version or not current["available"]:
            raise HTTPException(409, "Round changed. Refresh to review the latest plan.")
        # The round/version key collapses duplicates. A generation guards
        # against late retries overwriting a newer cancellation or recovery.
        job = conn.execute(text("""
            SELECT state, generation FROM preview_jobs WHERE round_id=:rid AND version=:version
        """), args).mappings().one_or_none()
        if job and job["generation"] == body.generation + 1 and job["state"] == args["state"]:
            return
        if body.generation != (job["generation"] if job else 0):
            raise HTTPException(409, "Preview request changed. Refresh before retrying.")
        if job and job["state"] == args["state"]:
            return
        conn.execute(text("""
            INSERT INTO preview_jobs (round_id, version, organizer, run_at, state, generation)
            SELECT id, :version, :owner, request_cutoff, :state, :generation + 1 FROM rounds WHERE id=:rid
            ON CONFLICT (round_id, version) DO UPDATE SET state=excluded.state,
                generation=excluded.generation, attempts=0, run_at=excluded.run_at, organizer=excluded.organizer
        """), args)


def run_one(engine: Engine) -> bool:
    with engine.begin() as conn:
        conn.execute(text("SET LOCAL lock_timeout = '500ms'"))
        conn.execute(text("SET LOCAL statement_timeout = '3s'"))
        job = conn.execute(text("""
            SELECT j.round_id, j.organizer, j.version, j.attempts, j.generation,
                   (r.phase='open' AND j.version=r.snapshot_version AND r.organizer=j.organizer
                    AND organization_access(r.organization_id, j.organizer, true)
                    AND clock_timestamp() < r.proposal_expiry) AS valid
            FROM preview_jobs j JOIN rounds r ON r.id=j.round_id
            WHERE j.state='queued' AND j.run_at <= statement_timestamp()
            ORDER BY j.run_at, j.round_id LIMIT 1
        """)).mappings().one_or_none()
        if not job:
            return False
        state = "stale"
        if job["valid"]:
            try:
                with conn.begin_nested():
                    prepare(conn, job["round_id"], job["organizer"], job)
                state = "done"
            except HTTPException as exc:
                if exc.status_code not in (403, 409):
                    state = "dead"
            except (SQLAlchemyError, ValueError):
                state = "dead" if job["attempts"] >= 2 else "queued"
                logging.warning("Preview failed on attempt %d, state %s", job["attempts"] + 1, state)
        updated = conn.execute(text("""
            UPDATE preview_jobs SET state=:state, attempts=attempts+1,
              run_at=clock_timestamp() + interval '5 seconds' * (1 << attempts)
            WHERE round_id=:round_id AND version=:version AND generation=:generation
              AND attempts=:attempts AND state='queued'
        """), dict(job, state=state))
        return updated.rowcount == 1


def run_due(engine: Engine) -> None:
    deadline = monotonic() + 1
    for _ in range(4):
        if monotonic() >= deadline or not run_one(engine):
            break
