"""Write audit entries on the same connection as the change they describe."""

from datetime import datetime
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query, Response
from pydantic import BaseModel
from sqlalchemy import Connection, text

from .preferences import User, database
from .roster import AcademicSection

router = APIRouter()


def require_admin(conn: Connection, organization_id: UUID, owner: str) -> None:
    admin = conn.scalar(text("""
        SELECT 1 FROM organization_members
        WHERE organization_id = :org AND subject = :owner AND role = 'admin' FOR SHARE
    """), {"org": organization_id, "owner": owner})
    if not admin:
        raise HTTPException(403, "This action requires an administrator of this organization")


def record(conn: Connection, org: UUID, actor: str, action: str, target: str, section: UUID | None = None) -> None:
    conn.execute(text("""
        INSERT INTO organization_history (organization_id, actor, action, target, section_id)
        VALUES (:org, :actor, :action, :target, :section)
    """), {"org": org, "actor": actor, "action": action, "target": target, "section": section})


class Entry(BaseModel):
    id: int
    occurred_at: datetime
    actor: str
    action: str
    target: str
    academic: AcademicSection | None


@router.get("/organizations/{org}/history")
def history(org: UUID, owner: User, response: Response, before: int = Query(2**63 - 1, gt=0, lt=2**63)) -> list[Entry]:
    response.headers["Cache-Control"] = "no-store"
    with database().begin() as conn:
        require_admin(conn, org, owner)
        rows = conn.execute(text("""
            SELECT id, occurred_at, actor, action, target, academic_details(section_id) AS academic
            FROM organization_history WHERE organization_id = :org AND id < :before
            ORDER BY id DESC LIMIT 25
        """), {"org": org, "before": before}).mappings()
        return [Entry.model_validate(row) for row in rows]
