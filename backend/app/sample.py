"""A private six-person round that lets any signed-in visitor rehearse one real exchange.

The visitor owns the 09:00 seat. Five simulated students have already answered, so the only vote left is the visitor's.
Nothing here widens who may create real rounds: the round belongs to the visitor and holds only simulated classmates.
"""

from datetime import datetime, timedelta, timezone
from uuid import UUID

from fastapi import APIRouter, HTTPException
from sqlalchemy import text

from .preferences import ADD, User, database
from .publication import PUBLISH, prepare
from .roster import Assignment, Roster, import_statement

router = APIRouter()
TITLE = "Sample round"
LIMIT = 3
SEATS = ["09:00", "09:30", "10:00", "10:30", "11:00", "11:30"]
SIMULATED = ["sample-B", "sample-C", "sample-D", "sample-E", "sample-F"]
# Seat numbers each person accepts. This is the six-person example from the README: pairing the visitor with
# the second seat would block two separate three-way rotations.
CHOICES = [[1, 2], [0, 4], [3], [0], [5], [1]]


def build(visitor: str, now: datetime) -> Roster:
    owners = [visitor, *SIMULATED]
    return Roster(
        title=TITLE, activity_type="interview", venue="Practice room",
        instructions="A private rehearsal. Five classmates are simulated and have already answered. "
                     "Nothing here touches a real schedule.",
        organizer=visitor, time_zone="UTC",
        request_cutoff=now - timedelta(hours=1), proposal_expiry=now + timedelta(days=3),
        assignments=[Assignment(owner=owner, slot=slot) for owner, slot in zip(owners, SEATS, strict=True)],
    )


@router.post("/rounds/sample", status_code=201)
def create_sample(visitor: User) -> dict[str, UUID]:
    now = datetime.now(timezone.utc)
    with database().begin() as conn:
        # One transaction per visitor at a time, so two quick clicks cannot pass the limit together.
        conn.execute(text("SELECT pg_advisory_xact_lock(hashtext(:key))"), {"key": "sample:" + visitor})
        taken = conn.scalar(text("SELECT count(*) FROM rounds WHERE organizer = :o AND title = :t"),
                            {"o": visitor, "t": TITLE})
        if taken >= LIMIT:
            raise HTTPException(409, f"You already have {LIMIT} sample rounds. Open one from My rounds.")
        roster = build(visitor, now)
        rid = conn.execute(import_statement(roster)).scalar_one()
        for owner, seat in zip([visitor, *SIMULATED], CHOICES, strict=True):
            conn.execute(ADD, [dict(rid=rid, owner=owner, slot=SEATS[i]) for i in seat])
        plan = prepare(conn, rid, visitor)
        conn.execute(PUBLISH, dict(rid=rid, owner=visitor, version=plan.version)).scalar_one()
        members = conn.execute(text("SELECT proposal_id, owner FROM proposal_members WHERE round_id = :rid"),
                               {"rid": rid}).all()
        for proposal, actor in members:
            if actor in SIMULATED:
                if conn.scalar(text("SELECT cast_vote(:p, :a, 'accept')"), {"p": proposal, "a": actor}) != "recorded":
                    raise RuntimeError("A simulated vote could not be recorded")
    return {"round_id": rid}
