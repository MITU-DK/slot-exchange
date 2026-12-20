"""Single-use links that let a student take over a placeholder seat in a round that is still collecting choices.

The link holds a random secret. Only its SHA-256 hash is stored, so a database copy cannot be turned into links.
"""

import hashlib
import secrets

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import text

from .preferences import User, database

router = APIRouter()


class Seat(BaseModel):
    owner: str = Field(min_length=1, max_length=200)


class Claim(BaseModel):
    code: str = Field(min_length=1, max_length=200)


def digest(code: str) -> bytes:
    return hashlib.sha256(code.encode()).digest()


@router.post("/rounds/{round_id}/join-links", status_code=201)
def make_link(round_id: str, seat: Seat, organizer: User) -> dict[str, str]:
    code = secrets.token_urlsafe(24)
    with database().begin() as conn:
        round_ = conn.execute(text("SELECT organizer, phase FROM rounds WHERE id = :r FOR SHARE"),
                              {"r": round_id}).one_or_none()
        if round_ is None or round_.organizer != organizer:
            raise HTTPException(403, "Only this round’s organizer can make join links")
        if round_.phase != "open":
            raise HTTPException(409, "Join links can only be made before the round is frozen")
        if not conn.scalar(text("SELECT 1 FROM assignments WHERE round_id = :r AND owner = :o"),
                           {"r": round_id, "o": seat.owner}):
            raise HTTPException(404, "This round has no such seat")
        if conn.scalar(text("SELECT 1 FROM join_links WHERE round_id = :r AND owner = :o AND claimed_at IS NOT NULL"),
                       {"r": round_id, "o": seat.owner}):
            raise HTTPException(409, "This seat is already claimed")
        conn.execute(text("""
            INSERT INTO join_links (round_id, owner, code_hash) VALUES (:r, :o, :h)
            ON CONFLICT (round_id, owner) DO UPDATE SET code_hash = :h, created_at = clock_timestamp()
        """), {"r": round_id, "o": seat.owner, "h": digest(code)})
    return {"owner": seat.owner, "code": code}


@router.post("/rounds/join")
def claim(body: Claim, student: User) -> dict[str, str]:
    with database().begin() as conn:
        link = conn.execute(text("SELECT round_id, owner, claimed_at FROM join_links WHERE code_hash = :h FOR UPDATE"),
                            {"h": digest(body.code)}).one_or_none()
        if link is None:
            raise HTTPException(404, "This join link is not valid. Ask your organizer for a new one.")
        if link.claimed_at is not None:
            raise HTTPException(409, "This join link was already used. Ask your organizer for a new one.")
        phase = conn.scalar(text("SELECT phase FROM rounds WHERE id = :r FOR SHARE"), {"r": link.round_id})
        if phase != "open":
            raise HTTPException(409, "A seat can only be claimed before the round is frozen")
        if conn.scalar(text("SELECT 1 FROM assignments WHERE round_id = :r AND owner = :o"),
                       {"r": link.round_id, "o": student}):
            raise HTTPException(409, "You already have a seat in this round")
        # ON UPDATE CASCADE moves the seat's choices, history and this row with it. Marking it claimed makes it single-use.
        conn.execute(text("UPDATE join_links SET claimed_at = clock_timestamp() WHERE round_id = :r AND owner = :o"),
                     {"r": link.round_id, "o": link.owner})
        conn.execute(text("UPDATE assignments SET owner = :new WHERE round_id = :r AND owner = :old"),
                     {"new": student, "r": link.round_id, "old": link.owner})
    return {"round_id": str(link.round_id)}
