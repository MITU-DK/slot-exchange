"""Templates reuse event settings only within the creator's original scope."""

from uuid import UUID

from fastapi import APIRouter, HTTPException, Response
from pydantic import BaseModel, ConfigDict, StrictBool
from sqlalchemy import text

from .auth import can_create
from .preferences import User, database
from .roster import RoundContext

router = APIRouter(prefix="/templates")


class Template(RoundContext):
    id: UUID
    title: str
    section_id: UUID | None
    timed: bool
    shared: bool
    teams: bool
    requires_faculty: bool


class Bookmark(BaseModel):
    model_config = ConfigDict(extra="forbid")
    saved: StrictBool


@router.put("/{rid}", status_code=204)
def bookmark(rid: UUID, body: Bookmark, owner: User) -> None:
    with database().begin() as conn:
        if not conn.scalar(text("""
            UPDATE rounds SET template = :saved
            WHERE id = :rid AND organizer = :owner
              AND (organization_id IS NOT NULL OR :standalone)
              AND organization_access(organization_id, :owner, true)
            RETURNING id
        """), {"rid": rid, "owner": owner, "saved": body.saved, "standalone": can_create(owner)}):
            raise HTTPException(403, "Only the current round organizer can save this template")


@router.get("")
def templates(owner: User, response: Response, organization_id: UUID | None = None) -> list[Template]:
    response.headers["Cache-Control"] = "no-store"
    if organization_id is None and not can_create(owner):
        raise HTTPException(403, "Only organizers can use templates")
    with database().connect() as conn:
        rows = conn.execute(text("""
            SELECT id, title, objective, activity_type, venue, instructions, section_id, requires_faculty,
                EXISTS (SELECT FROM assignments WHERE round_id = r.id AND team IS NOT NULL) AS teams,
                EXISTS (SELECT FROM slots WHERE round_id = r.id AND starts_at IS NOT NULL) AS timed,
                EXISTS (SELECT FROM slots WHERE round_id = r.id AND session_name IS NOT NULL) AS shared
            FROM rounds r WHERE template AND organizer = :owner
              AND organization_id IS NOT DISTINCT FROM CAST(:org AS uuid)
              AND organization_access(organization_id, :owner, true)
            ORDER BY title, request_cutoff DESC, id
        """), {"owner": owner, "org": organization_id}).mappings()
        return [Template.model_validate(row) for row in rows]
