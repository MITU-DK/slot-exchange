"""Organization administrators issue single-scope, expiring credentials."""
from datetime import datetime
from hashlib import sha256
from secrets import token_urlsafe
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import Connection, text

from .roster import Roster, insert_roster
from .analytics import Term, reports
from .history import record, require_admin
from .preferences import User, database

router = APIRouter()
Scope = Literal["rounds:read", "reports:read", "rosters:write"]
Bearer = Annotated[HTTPAuthorizationCredentials | None, Depends(HTTPBearer(auto_error=False))]


class NewKey(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    label: str = Field(min_length=1, max_length=60)
    scope: Scope
    days: int = Field(default=30, ge=1, le=90, strict=True)


class Key(BaseModel):
    id: UUID
    label: str
    scope: Scope
    expires_at: datetime


class Issued(Key):
    token: str


@router.get("/organizations/{org}/keys")
def keys(org: UUID, owner: User, response: Response) -> list[Key]:
    response.headers["Cache-Control"] = "no-store"
    with database().begin() as conn:
        require_admin(conn, org, owner)
        rows = conn.execute(text("""
            SELECT id, label, scope, expires_at FROM integration_keys
            WHERE organization_id=:org AND revoked_at IS NULL AND expires_at>clock_timestamp()
            ORDER BY created_at DESC
        """), {"org": org}).mappings()
        return [Key.model_validate(row) for row in rows]


@router.post("/organizations/{org}/keys", status_code=201)
def issue(org: UUID, body: NewKey, owner: User, response: Response) -> Issued:
    response.headers["Cache-Control"] = "no-store"
    with database().begin() as conn:
        require_admin(conn, org, owner)
        secret = "sx_" + token_urlsafe(32)
        row = conn.execute(text("""
            INSERT INTO integration_keys(organization_id, issued_by, label, scope, digest, expires_at)
            VALUES (:org,:owner,:label,:scope,:digest,clock_timestamp()+:days * interval '1 day')
            RETURNING id, label, scope, expires_at
        """), dict(org=org, owner=owner, digest=sha256(secret.encode()).digest(), **body.model_dump())).mappings().one()
        record(conn, org, owner, "Issued API key", str(row["id"]))
        return Issued(**row, token=secret)


@router.delete("/organizations/{org}/keys/{key_id}", status_code=204)
def revoke(org: UUID, key_id: UUID, owner: User) -> None:
    with database().begin() as conn:
        require_admin(conn, org, owner)
        changed = conn.scalar(text("""
            UPDATE integration_keys SET revoked_at=clock_timestamp()
            WHERE organization_id=:org AND id=:key AND revoked_at IS NULL RETURNING id
        """), {"org": org, "key": key_id})
        if changed:
            record(conn, org, owner, "Revoked API key", str(key_id))


def authorize(conn: Connection, credential: HTTPAuthorizationCredentials | None, scope: Scope) -> UUID:
    return authorized_key(conn, credential, scope)["organization_id"]


def authorized_key(conn: Connection, credential: HTTPAuthorizationCredentials | None, scope: Scope):
    row = None
    if credential:
        row = conn.execute(text("""
            SELECT k.organization_id, k.scope, k.issued_by, k.id FROM integration_keys k
            JOIN organization_members m ON m.organization_id=k.organization_id AND m.subject=k.issued_by
            WHERE digest=:digest AND revoked_at IS NULL AND expires_at>clock_timestamp()
              AND m.role='admin' FOR SHARE OF k,m
        """), {"digest": sha256(credential.credentials.encode()).digest()}).mappings().one_or_none()
    if not row:
        raise HTTPException(401, "A valid API key is required", headers={"WWW-Authenticate": "Bearer"})
    if row["scope"] != scope:
        raise HTTPException(403, f"This endpoint requires {scope}")
    return row


class RoundInfo(BaseModel):
    id: UUID
    phase: str
    version: int
    request_cutoff: datetime
    proposal_expiry: datetime


@router.get("/v1/rounds", tags=["Campus API"])
def list_rounds(credential: Bearer, response: Response, after: UUID | None = None,
                limit: int = Query(default=50, ge=1, le=100)) -> list[RoundInfo]:
    """Use rounds:read. Pass the last returned ID as after for the next page."""
    response.headers["Cache-Control"] = "no-store"
    with database().begin() as conn:
        org = authorize(conn, credential, "rounds:read")
        rows = conn.execute(text("""
            SELECT id, phase, snapshot_version AS version, request_cutoff, proposal_expiry
            FROM rounds WHERE organization_id=:org AND (CAST(:after AS uuid) IS NULL OR id>:after)
            ORDER BY id LIMIT :limit
        """), {"org": org, "after": after, "limit": limit}).mappings()
        return [RoundInfo.model_validate(row) for row in rows]


@router.get("/v1/reports", tags=["Campus API"])
def semester_reports(credential: Bearer, response: Response) -> list[Term]:
    """Use reports:read for the same suppressed semester aggregates as the admin view."""
    response.headers["Cache-Control"] = "no-store"
    with database().begin() as conn:
        return reports(conn, authorize(conn, credential, "reports:read"))


@router.put("/v1/rosters/{external_id}", tags=["Campus API"])
def upload_roster(external_id: UUID, roster: Roster, credential: Bearer, response: Response) -> dict[str, UUID]:
    """Use a stable UUID per campus event. The organizer must be the issuing admin.

    Retry the same validated roster with the same UUID to retrieve the existing round.
    Changed data under that UUID returns 409. This endpoint never replaces assignments.
    """
    response.headers["Cache-Control"] = "no-store"
    with database().begin() as conn:
        key = authorized_key(conn, credential, "rosters:write")
        org = key["organization_id"]
        if roster.organization_id != org or roster.organizer != key["issued_by"]:
            raise HTTPException(403, "Use the key's organization and issuing administrator")
        params = {"org": org, "external": external_id}
        digest = sha256(roster.model_dump_json().encode()).digest()
        # Serialize retries for just this campus event through commit or rollback.
        conn.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:event, 42))"),
                     {"event": f"roster:{org}:{external_id}"})
        existing = conn.execute(text("""
            SELECT payload_hash, round_id FROM roster_imports
            WHERE organization_id=:org AND external_id=:external
        """), params).mappings().one_or_none()
        if existing:
            if existing["payload_hash"] != digest:
                raise HTTPException(409, "This import ID already belongs to a different roster")
            return {"round_id": existing["round_id"]}
        if roster.request_cutoff <= conn.scalar(text("SELECT clock_timestamp()")):
            raise HTTPException(422, "Choose a future request cutoff")
        try:
            rid = insert_roster(conn, roster)
        except PermissionError as error:
            raise HTTPException(403, str(error)) from error
        except ValueError as error:
            raise HTTPException(422, str(error)) from error
        conn.execute(text("""
            INSERT INTO roster_imports (organization_id, external_id, payload_hash, round_id)
            VALUES (:org, :external, :digest, :rid)
        """), dict(params, digest=digest, rid=rid))
        record(conn, org, roster.organizer, "Imported campus roster", f"{rid} via key {key['id']}", roster.section_id)
        response.status_code = 201
        return {"round_id": rid}
