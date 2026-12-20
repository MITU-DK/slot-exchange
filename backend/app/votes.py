from typing import Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict
from sqlalchemy import text

from .limits import consume
from .preferences import User, database
from .waitlist import replace_decline

router = APIRouter()


class Vote(BaseModel):
    model_config = ConfigDict(extra="forbid")
    decision: Literal["accept", "decline"]


@router.post("/proposals/{proposal_id}/votes", status_code=204)
def vote(proposal_id: UUID, body: Vote, owner: User) -> None:
    consume(database(), owner, "vote")
    with database().begin() as connection:
        if body.decision == "decline":
            connection.execute(text("""
                SELECT r.id FROM rounds r JOIN proposal_members m ON m.round_id=r.id
                WHERE m.proposal_id=:pid AND m.owner=:actor FOR UPDATE OF r
            """), {"pid": proposal_id, "actor": owner})
        result = connection.execute(
            text("""
                SELECT CASE WHEN EXISTS (
                    SELECT 1 FROM proposals p JOIN rounds r ON p.round_id = r.id
                    WHERE p.id = :pid AND organization_access(r.organization_id, :actor, false)
                ) THEN cast_vote(:pid, :actor, :choice) ELSE 'forbidden' END
            """),
            {"pid": proposal_id, "actor": owner, "choice": body.decision},
        ).scalar_one()

        if body.decision == "decline" and result == "recorded":
            replace_decline(connection, proposal_id, owner)

    # Commit a newly detected expiry before reporting that the vote was refused.
    if result == "forbidden":
        raise HTTPException(403, "You are not a member of this proposal")
    if result == "conflict":
        raise HTTPException(409, "Your response is already recorded and cannot be changed")
    if result == "schedule_conflict":
        raise HTTPException(409, "Another assignment overlaps the proposed time. This exchange was cancelled.")
    if result == "invalidated":
        raise HTTPException(409, "Slot ownership changed. This exchange was cancelled")
    if result == "closed":
        raise HTTPException(409, "This proposal is closed")
    if result not in ("recorded", "repeat"):
        raise RuntimeError("Unexpected voting result")
