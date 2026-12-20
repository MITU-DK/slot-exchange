"""Membership administration is independent of access to an individual round."""

from typing import Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import Connection, text
from sqlalchemy.exc import IntegrityError

from .auth import can_create
from .history import record, require_admin
from .preferences import User, database
from .roster import AcademicSection, SectionInput, member_addresses

router = APIRouter(prefix="/organizations")


class OrganizationName(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    name: str = Field(min_length=1, max_length=100)


class Settings(OrganizationName):
    invitation_days: int = Field(ge=1, le=30, strict=True)


class Membership(OrganizationName):
    invitation_days: int | None = None
    id: UUID
    role: Literal["admin", "organizer", "member"]


class NewMember(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    subject: str = Field(min_length=1, max_length=255)
    role: Literal["organizer", "member"]


@router.get("", response_model_exclude_none=True)
def memberships(owner: User, response: Response) -> list[Membership]:
    response.headers["Cache-Control"] = "no-store"
    with database().connect() as conn:
        rows = conn.execute(text("""
            SELECT o.id, o.name, CASE WHEN m.role = 'admin' THEN o.invitation_days END AS invitation_days,
                   m.role FROM organizations o
            JOIN organization_members m ON m.organization_id = o.id
            WHERE m.subject = :owner ORDER BY o.name, o.id
        """), {"owner": owner}).mappings()
        return [Membership.model_validate(row) for row in rows]


@router.post("", status_code=201)
def create_organization(body: OrganizationName, owner: User) -> Membership:
    if not can_create(owner):
        raise HTTPException(403, "This account cannot create organizations")
    with database().begin() as conn:
        org = conn.execute(text("""
            INSERT INTO organizations (name, created_by) VALUES (:name, :owner)
            ON CONFLICT DO NOTHING RETURNING id
        """), {"name": body.name, "owner": owner}).scalar_one_or_none()
        if org is None:
            raise HTTPException(409, "You already created an organization with this name")
        conn.execute(text("""
            INSERT INTO organization_members (organization_id, subject, role)
            VALUES (:org, :owner, 'admin')
        """), {"org": org, "owner": owner})
        record(conn, org, owner, "Created organization", body.name)
    return Membership(id=org, name=body.name, role="admin", invitation_days=7)


@router.post("/{organization_id}/members", status_code=204)
def add_member(organization_id: UUID, body: NewMember, owner: User) -> None:
    with database().begin() as conn:
        require_admin(conn, organization_id, owner)
        added = conn.scalar(text("""
            INSERT INTO organization_members (organization_id, subject, role)
            VALUES (:org, :subject, :role) ON CONFLICT DO NOTHING RETURNING 1
        """), {"org": organization_id, **body.model_dump()})
        if not added:
            raise HTTPException(409, "This roster ID already belongs to the organization")
        record(conn, organization_id, owner, "Added " + body.role, body.subject)


@router.post("/{org}/sections", status_code=201)
def create_section(org: UUID, body: SectionInput, owner: User) -> AcademicSection:
    with database().begin() as conn:
        require_admin(conn, org, owner)
        section_id = conn.scalar(text("""
            INSERT INTO academic_sections (organization_id, department, semester, course, section)
            VALUES (:org, :department, :semester, :course, :section)
            ON CONFLICT DO NOTHING RETURNING id
        """), {"org": org, **body.model_dump()})
        if not section_id:
            raise HTTPException(409, "This section already exists for the course and semester")
        record(conn, org, owner, "Created section", body.course, section_id)
        return AcademicSection(id=section_id, **body.model_dump())


@router.get("/{org}/sections")
def list_sections(org: UUID, owner: User, response: Response) -> list[AcademicSection]:
    response.headers["Cache-Control"] = "no-store"
    with database().connect() as conn:
        if not conn.scalar(text("SELECT organization_access(:org, :owner, true)"), {"org": org, "owner": owner}):
            raise HTTPException(403, "Only organization managers can browse sections")
        rows = conn.execute(text("""
            SELECT id, department, semester, course, section FROM academic_sections
            WHERE organization_id = :org ORDER BY department, semester, course, section
        """), {"org": org}).mappings()
        return [AcademicSection.model_validate(row) for row in rows]


class DelegateInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    subject: str = Field(min_length=1, max_length=255)
    role: Literal["faculty", "coordinator"]


class Delegate(DelegateInput):
    id: UUID


DELEGATES = "/{org}/sections/{section}/delegates"


def require_section_admin(conn: Connection, org: UUID, section: UUID, owner: str) -> None:
    require_admin(conn, org, owner)
    if not conn.scalar(text("""
        SELECT 1 FROM academic_sections WHERE organization_id = :org AND id = :section FOR SHARE
    """), {"org": org, "section": section}):
        raise HTTPException(404, "Section not found in this organization")


@router.get(DELEGATES)
def delegates(org: UUID, section: UUID, owner: User, response: Response) -> list[Delegate]:
    response.headers["Cache-Control"] = "no-store"
    with database().begin() as conn:
        require_section_admin(conn, org, section, owner)
        rows = conn.execute(text("""
            SELECT id, subject, role FROM section_delegates
            WHERE organization_id = :org AND section_id = :section ORDER BY subject
        """), {"org": org, "section": section}).mappings()
        return [Delegate.model_validate(row) for row in rows]


@router.post(DELEGATES, status_code=201)
def grant_delegate(org: UUID, section: UUID, body: DelegateInput, owner: User) -> Delegate:
    with database().begin() as conn:
        require_section_admin(conn, org, section, owner)
        subject = body.subject
        if "@" in subject:
            email = subject.lower()
            subject = member_addresses(conn, org, [email]).get(email)
        if not subject or not conn.scalar(text("""
            SELECT 1 FROM organization_members WHERE organization_id = :org AND subject = :subject
            FOR KEY SHARE
        """), {"org": org, "subject": subject}):
            raise HTTPException(422, "Use an existing member’s roster ID or accepted invitation email")
        grant = conn.scalar(text("""
            INSERT INTO section_delegates (organization_id, section_id, subject, role, granted_by)
            VALUES (:org, :section, :subject, :role, :owner)
            ON CONFLICT DO NOTHING RETURNING id
        """), {"org": org, "section": section, "subject": subject, "role": body.role, "owner": owner})
        if not grant:
            raise HTTPException(409, "Revoke the existing role before granting a new one")
        record(conn, org, owner, "Granted " + body.role + " access", subject, section)
        return Delegate(id=grant, subject=subject, role=body.role)


@router.delete(DELEGATES + "/{grant}", status_code=204)
def revoke_delegate(org: UUID, section: UUID, grant: UUID, owner: User) -> None:
    with database().begin() as conn:
        require_section_admin(conn, org, section, owner)
        removed = conn.execute(text("""
            DELETE FROM section_delegates
            WHERE organization_id = :org AND section_id = :section AND id = :grant RETURNING role, subject
        """), {"org": org, "section": section, "grant": grant}).mappings().one_or_none()
        if not removed:
            raise HTTPException(404, "This section grant no longer exists")
        record(conn, org, owner, "Revoked " + removed["role"] + " access", removed["subject"], section)


@router.put("/{org}/settings", status_code=204)
def update_settings(org: UUID, body: Settings, owner: User) -> None:
    with database().begin() as conn:
        require_admin(conn, org, owner)
        previous = conn.execute(text("""
            SELECT name, invitation_days FROM organizations WHERE id = :org FOR UPDATE
        """), {"org": org}).mappings().one()
        if previous == body.model_dump():
            return
        try:
            conn.execute(text("""
                UPDATE organizations SET name = :name, invitation_days = :invitation_days WHERE id = :org
            """), {"org": org, **body.model_dump()})
        except IntegrityError as exc:
            if getattr(exc.orig, "sqlstate", None) != "23505":
                raise
            raise HTTPException(409, "An organization with this name already exists") from exc
        if previous["name"] != body.name:
            record(conn, org, owner, "Renamed organization", f"{previous['name']} → {body.name}")
        if previous["invitation_days"] != body.invitation_days:
            record(conn, org, owner, "Changed invitation lifetime",
                   f"{previous['invitation_days']} → {body.invitation_days} days")
