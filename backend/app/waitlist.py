"""A decline can reopen a single cycle, never a finalized schedule."""

from uuid import UUID

from fastapi import APIRouter, HTTPException
from sqlalchemy import Connection, text

from .cycles import find_cycles
from .preferences import LOCK, PERSONAL, User, database
from .publication import ROSTER

router = APIRouter(prefix="/rounds")


@router.put("/{round_id}/me/waitlist", status_code=204)
def join(round_id: UUID, owner: User) -> None:
    args = {"rid": round_id, "owner": owner}
    with database().begin() as conn:
        if not conn.scalar(LOCK, args):
            raise HTTPException(403, "You are not a participant in this round")
        if not conn.execute(PERSONAL, args).mappings().one()["can_wait"]:
            raise HTTPException(409, "The waitlist is unavailable. Check your current offer.")
        conn.execute(text("""
            INSERT INTO waitlist (round_id, owner) VALUES (:rid, :owner)
            ON CONFLICT (round_id, owner) DO NOTHING
        """), args)


@router.delete("/{round_id}/me/waitlist", status_code=204)
def leave(round_id: UUID, owner: User) -> None:
    args = {"rid": round_id, "owner": owner}
    with database().begin() as conn:
        if not conn.scalar(LOCK, args):
            raise HTTPException(403, "You are not a participant in this round")
        removed = conn.execute(text("DELETE FROM waitlist WHERE round_id=:rid AND owner=:owner"), args)
        if removed.rowcount:
            # New tickets append. Only removals can change earlier readers' positions.
            conn.execute(text("SELECT pg_notify('slot_changes', :topic)"), {"topic": f"waiting-{round_id}"})


def replace_decline(conn: Connection, pid: UUID, actor: str) -> None:
    # The caller holds the round lock shared with queue changes and other declines.
    rid = conn.scalar(text("""
        SELECT r.id FROM rounds r JOIN proposals p ON p.round_id = r.id
        WHERE p.id=:pid AND p.state='declined' AND NOT r.requires_faculty
          AND r.phase='published' AND clock_timestamp() < p.expires_at
    """), {"pid": pid})
    if not rid:
        return
    args = {"rid": rid, "pid": pid}
    waiting = conn.scalars(text("""
        SELECT owner FROM waitlist w WHERE round_id=:rid AND NOT EXISTS (
            SELECT FROM proposal_members m WHERE m.round_id=w.round_id AND m.owner=w.owner
        ) ORDER BY ticket
    """), args).all()
    if not waiting:
        return
    others = set(conn.scalars(text("SELECT owner FROM proposal_members WHERE proposal_id=:pid"), args)) - {actor}
    roster = {row["owner"]: dict(row) for row in conn.execute(ROSTER, args).mappings()}
    if roster[actor]["team"]:
        return
    for candidate in waiting:
        participants = [roster[name] for name in others | {candidate}]
        slots = {row["slot"] for row in participants}
        rows = [dict(row, accepts=[s for s in row["accepts"] if s in slots]) for row in participants]
        cycles = [cycle for cycle in find_cycles(rows) if len(cycle) == len(rows)]
        if not cycles:
            continue
        cycle = min(cycles)
        new = conn.scalar(text("""
            INSERT INTO proposals (round_id, snapshot_version, cycle_number, expires_at, replaces)
            SELECT round_id, snapshot_version,
                   (SELECT max(cycle_number)+1 FROM proposals WHERE round_id=:rid), expires_at, id
            FROM proposals WHERE id=:pid AND clock_timestamp() < expires_at RETURNING id
        """), args)
        if not new:
            return
        conn.execute(text("UPDATE proposal_members SET archived=true WHERE proposal_id=:pid"), args)
        conn.execute(text("""
            INSERT INTO proposal_members (round_id, proposal_id, owner, original_slot, offered_slot)
            VALUES (:rid, :new, :owner, :original, :offered)
        """), [dict(rid=rid, new=new, owner=name, original=roster[name]["slot"], offered=roster[donor]["slot"])
               for name, donor in zip(cycle, cycle[1:] + cycle[:1])])
        conn.execute(text("DELETE FROM waitlist WHERE round_id=:rid AND owner=:candidate"),
                     dict(rid=rid, candidate=candidate))
        conn.execute(text("""
            UPDATE round_activity SET read_at=clock_timestamp()
            WHERE round_id=:rid AND kind IN ('unmatched','declined')
            AND owner IN (SELECT owner FROM proposal_members WHERE proposal_id=:new)
        """), dict(rid=rid, new=new))
        conn.execute(text("""
            INSERT INTO round_activity (round_id, owner, kind)
            SELECT round_id, owner, 'offered' FROM proposal_members WHERE proposal_id=:new
            ON CONFLICT (round_id, owner, kind) DO UPDATE
                SET id=excluded.id, occurred_at=excluded.occurred_at, read_at=NULL
        """), {"new": new})
        return
