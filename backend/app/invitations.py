"""An invitation ID locates a request. It never grants access on its own."""

from datetime import datetime
from uuid import UUID

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import text

from .auth import identity
from .history import record, require_admin
from .preferences import User, database

router = APIRouter()


class InviteAddress(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, str_to_lower=True)
    email: str = Field(max_length=254, pattern=r"^[^@\s]+@[^@\s.]+(?:\.[^@\s.]+)+$")


class PendingInvite(BaseModel):
    id: UUID
    email: str
    expires_at: datetime


class InboxItem(BaseModel):
    id: UUID
    organization: str
    expires_at: datetime


@router.post("/organizations/{org}/invitations", status_code=201)
def invite(org: UUID, body: InviteAddress, owner: User, response: Response) -> PendingInvite:
    response.headers["Cache-Control"] = "no-store"
    params = {"org": org, "owner": owner, "email": body.email}
    with database().begin() as conn:
        require_admin(conn, org, owner)
        conn.execute(text("""
            UPDATE organization_invitations SET revoked_at = statement_timestamp()
            WHERE organization_id = :org AND email = :email AND expires_at <= statement_timestamp()
              AND accepted_at IS NULL AND revoked_at IS NULL
        """), params)
        row = conn.execute(text("""
            INSERT INTO organization_invitations (organization_id, email, invited_by, expires_at)
            SELECT id, :email, :owner, statement_timestamp() + make_interval(days => invitation_days)
            FROM organizations WHERE id = :org ON CONFLICT DO NOTHING RETURNING id, email, expires_at
        """), params).mappings().one_or_none()
        if row is None:
            raise HTTPException(409, "A pending invitation already exists for this address")
        record(conn, org, owner, "Created invitation", str(row["id"]))
        return PendingInvite.model_validate(row)


@router.get("/organizations/{org}/invitations")
def pending(org: UUID, owner: User, response: Response) -> list[PendingInvite]:
    response.headers["Cache-Control"] = "no-store"
    with database().begin() as conn:
        require_admin(conn, org, owner)
        rows = conn.execute(text("""
            SELECT id, email, expires_at FROM organization_invitations
            WHERE organization_id = :org AND expires_at > statement_timestamp()
              AND accepted_at IS NULL AND revoked_at IS NULL ORDER BY expires_at, id
        """), {"org": org}).mappings()
        return [PendingInvite.model_validate(row) for row in rows]


@router.delete("/organizations/{org}/invitations/{invite_id}", status_code=204)
def revoke(org: UUID, invite_id: UUID, owner: User) -> None:
    with database().begin() as conn:
        require_admin(conn, org, owner)
        updated = conn.scalar(text("""
            UPDATE organization_invitations SET revoked_at = clock_timestamp()
            WHERE organization_id = :org AND id = :id AND accepted_at IS NULL
              AND revoked_at IS NULL RETURNING id
        """), {"org": org, "id": invite_id})
        if updated is None:
            raise HTTPException(409, "This invitation is no longer pending")
        record(conn, org, owner, "Revoked invitation", str(invite_id))


@router.get("/invitations")
def inbox(request: Request, response: Response, owner: User) -> list[InboxItem]:
    response.headers["Cache-Control"] = "no-store"
    account = identity(request)
    if not account or not account[1]:
        return []
    with database().connect() as conn:
        rows = conn.execute(text("""
            SELECT i.id, o.name AS organization, i.expires_at
            FROM organization_invitations i JOIN organizations o ON i.organization_id = o.id
            WHERE i.email = :email AND i.accepted_at IS NULL AND i.revoked_at IS NULL
              AND i.expires_at > statement_timestamp() ORDER BY i.expires_at, i.id
        """), {"email": account[1]}).mappings()
        return [InboxItem.model_validate(row) for row in rows]


@router.post("/invitations/{invite_id}/accept", status_code=204)
def accept(invite_id: UUID, request: Request, owner: User) -> None:
    account = identity(request)
    if not account or not account[1]:
        raise HTTPException(403, "Sign in with the invited Google Workspace account")
    with database().begin() as conn:
        row = conn.execute(text("""
            SELECT organization_id, accepted_by FROM organization_invitations
            WHERE id = :id AND email = :email FOR UPDATE
        """), {"id": invite_id, "email": account[1]}).mappings().one_or_none()
        if not row:
            raise HTTPException(404, "Invitation unavailable for this account")
        if row["accepted_by"] == owner:
            return
        # Check the database clock after waiting on concurrent revocations.
        claimed = conn.scalar(text("""
            UPDATE organization_invitations SET accepted_by = :owner, accepted_at = clock_timestamp()
            WHERE id = :id AND revoked_at IS NULL AND accepted_at IS NULL
              AND expires_at > clock_timestamp() RETURNING id
        """), {"owner": owner, "id": invite_id})
        if not claimed:
            raise HTTPException(409, "This invitation is no longer available")
        conn.execute(text("""
            INSERT INTO organization_members (organization_id, subject, role)
            VALUES (:org, :owner, 'member') ON CONFLICT DO NOTHING
        """), {"org": row["organization_id"], "owner": owner})
        record(conn, row["organization_id"], owner, "Accepted invitation", str(invite_id))
