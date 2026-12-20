"""Import one organizer-supplied JSON roster as a new round."""

import argparse
import json
import os
import unicodedata
from pathlib import Path
from typing import Annotated, Literal
from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import (AfterValidator, AwareDatetime, BaseModel, ConfigDict, Field, StringConstraints,
                      ValidationError, model_validator)
from sqlalchemy import Connection, Engine, create_engine, text
from sqlalchemy.sql.elements import TextClause
from typing_extensions import Self

from backend.app.planner import LIVE_LIMIT, Objective
from backend.app.recurrence import Meeting, Weekly, expand

def _printable(value: str) -> str:
    # NUL breaks PostgreSQL text and the others hide in names, CSV cells and logs.
    if any(unicodedata.category(char)[0] == "C" for char in value):
        raise ValueError("Use letters, digits and punctuation only, without control or invisible characters")
    return value


Identifier = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200), AfterValidator(_printable)]


class Assignment(BaseModel):
    model_config = ConfigDict(extra="forbid")
    owner: Identifier
    slot: Identifier
    team: str | None = Field(default=None, max_length=80, pattern=r"\S", exclude_if=lambda value: value is None)
    session_name: str | None = Field(default=None, max_length=100, pattern=r"\S", exclude_if=lambda value: value is None)
    starts_at: AwareDatetime | None = Field(default=None, exclude_if=lambda value: value is None)
    ends_at: AwareDatetime | None = Field(default=None, exclude_if=lambda value: value is None)


class SectionInput(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")
    department: str = Field(min_length=1, max_length=80)
    semester: str = Field(min_length=1, max_length=40)
    course: str = Field(min_length=1, max_length=100)
    section: str = Field(min_length=1, max_length=40)


class AcademicSection(SectionInput):
    id: UUID


class RoundContext(BaseModel):
    objective: Objective = "satisfaction"
    activity_type: Literal[
        "interview", "lab", "viva", "presentation", "mentorship", "workshop", "office_hours"
    ] = "interview"
    venue: str = Field(default="", max_length=120)
    instructions: str = Field(default="", max_length=600)


class Roster(RoundContext):
    model_config = ConfigDict(extra="forbid")
    title: str = Field(default="Mock interviews", max_length=100, pattern=r"\S")
    organization_id: UUID | None = None
    section_id: UUID | None = None
    organizer: Identifier
    time_zone: str
    request_cutoff: AwareDatetime
    proposal_expiry: AwareDatetime
    requires_faculty: bool = False
    weekly: Weekly | None = None
    assignments: list[Assignment] = Field(min_length=2, max_length=LIVE_LIMIT)

    @model_validator(mode="after")
    def check_round(self) -> Self:
        try:
            ZoneInfo(self.time_zone)
        except (ZoneInfoNotFoundError, ValueError) as error:
            raise ValueError("Unknown event time zone") from error
        if self.requires_faculty and not self.section_id:
            raise ValueError("Faculty approval requires an academic section")
        if self.section_id is not None and self.organization_id is None:
            raise ValueError("Select an organization before assigning a section")
        if self.proposal_expiry <= self.request_cutoff:
            raise ValueError("Proposal expiry must follow the request cutoff")
        owners: set[str] = set()
        folded: set[str] = set()
        slots: set[str] = set()
        teams: dict[str, tuple[str, str]] = {}
        grouped = any(row.team for row in self.assignments)
        sessions: dict[str, Assignment] = {}
        for number, row in enumerate(self.assignments, 1):
            if grouped:
                if not row.team or not row.session_name:
                    raise ValueError(f"Row {number}: every teammate needs a team and a session")
                identity = (row.team.strip(), row.session_name)
                if row.team != identity[0] or teams.setdefault(row.team.casefold(), identity) != identity:
                    raise ValueError(f"Row {number}: teammates must share one team name and session")
            if row.session_name is not None:
                name = row.session_name.strip()
                if name != row.session_name:
                    raise ValueError(f"Row {number}: remove surrounding spaces from the session name")
                first = sessions.setdefault(name.casefold(), row)
                if first.session_name != name or (first.starts_at, first.ends_at) != (row.starts_at, row.ends_at):
                    raise ValueError(f"Row {number}: seats in one session must share its name and times")
            elif self.assignments[0].session_name is not None:
                raise ValueError(f"Row {number}: every seat needs a session")
            if row.session_name and self.assignments[0].session_name is None:
                raise ValueError("Row 1: every seat needs a session")
            if (row.starts_at is None) != (row.ends_at is None):
                raise ValueError(f"Row {number}: enter both start and end")
            if row.starts_at is not None:
                if row.ends_at <= row.starts_at:
                    raise ValueError(f"Row {number}: end must follow start")
                if row.starts_at < self.proposal_expiry:
                    raise ValueError(f"Row {number}: slot starts before the response deadline")
            if row.owner in owners:
                raise ValueError(f"Row {number}: duplicate owner")
            if row.owner.casefold() in folded:
                raise ValueError(f"Row {number}: owner IDs that differ only by letter case are ambiguous")
            folded.add(row.owner.casefold())
            if row.slot in slots:
                raise ValueError(f"Row {number}: duplicate slot")
            owners.add(row.owner)
            slots.add(row.slot)
        if grouped and len(teams) < 2:
            raise ValueError("An exchange requires at least two teams")
        if self.weekly and (self.activity_type != "lab" or any(a.starts_at is None for a in self.assignments)):
            raise ValueError("Weekly schedules require a lab with times for every seat")
        return self

    def meetings(self) -> dict[str, list[Meeting]]:
        if not self.weekly:
            return {}
        sessions = {a.session_name or a.slot: (a.starts_at, a.ends_at) for a in self.assignments}
        return expand(self.weekly, ZoneInfo(self.time_zone), self.proposal_expiry, sessions)


def import_statement(roster: Roster) -> TextClause:
    schedule = roster.meetings()
    rows = []
    for seat in roster.assignments:
        row = seat.model_dump(mode="json")
        dates = schedule.get(seat.session_name or seat.slot)
        if dates:
            row.update(dates[0].model_dump(mode="json"))
            row["extra"] = [item.model_dump(mode="json") for item in dates[1:]]
        rows.append(row)
    return text("""
        WITH roster AS (
            SELECT * FROM jsonb_to_recordset(CAST(:rows AS jsonb)) AS r(owner text, slot text, starts_at timestamptz, ends_at timestamptz, session_name text, team text, extra jsonb)
        ), new_round AS (
            INSERT INTO rounds (objective, title, organizer, time_zone, request_cutoff, proposal_expiry,
                                activity_type, venue, instructions, organization_id, section_id, requires_faculty)
            VALUES (:objective, :title, :organizer, :zone, :cutoff, :expiry, :activity_type, :venue, :instructions, :organization_id, :section_id, :requires_faculty)
            RETURNING id
        ), new_slots AS (
            INSERT INTO slots (round_id, slot, starts_at, ends_at, session_name)
            SELECT id, slot, starts_at, ends_at, session_name FROM new_round CROSS JOIN roster
            RETURNING round_id, slot
        ), meetings AS (
            INSERT INTO lab_meetings (round_id, slot, starts_at, ends_at)
            SELECT round_id, slot, m.starts_at, m.ends_at FROM new_slots JOIN roster USING (slot)
            CROSS JOIN LATERAL jsonb_to_recordset(roster.extra) AS m(starts_at timestamptz, ends_at timestamptz)
        ), imported AS (
            INSERT INTO assignments (round_id, owner, slot, team)
            SELECT round_id, owner, slot, team FROM new_slots JOIN roster USING (slot)
        )
        SELECT id FROM new_round
    """).bindparams(
        objective=roster.objective, title=roster.title.strip(),
        activity_type=roster.activity_type,
        venue=roster.venue.strip(),
        instructions=roster.instructions.strip(),
        organizer=roster.organizer,
        organization_id=roster.organization_id,
        section_id=roster.section_id, requires_faculty=roster.requires_faculty,
        zone=roster.time_zone,
        cutoff=roster.request_cutoff,
        expiry=roster.proposal_expiry,
        rows=json.dumps(rows),
    )


def member_addresses(connection: Connection, org: UUID | None, emails: list[str]) -> dict[str, str]:
    # An address reused by two active members is ambiguous. Require a roster ID then.
    return dict(connection.execute(text("""
        SELECT i.email, min(i.accepted_by)
        FROM organization_invitations i
        JOIN organization_members m ON m.organization_id = i.organization_id
                                   AND m.subject = i.accepted_by
        WHERE i.organization_id = :org AND i.email = ANY(:emails)
        GROUP BY i.email HAVING count(DISTINCT i.accepted_by) = 1
    """), {"org": org, "emails": emails}).tuples().all())


def resolve_addresses(connection: Connection, roster: Roster) -> Roster:
    emails = [a.owner.lower() for a in roster.assignments if "@" in a.owner]
    if not emails:
        return roster
    addresses = member_addresses(connection, roster.organization_id, emails)
    resolved = []
    seen = set()
    for index, row in enumerate(roster.assignments, 1):
        subject = addresses.get(row.owner.lower()) if "@" in row.owner else row.owner
        if not subject:
            raise ValueError(f"Row {index} needs an accepted invitation email or a roster ID")
        if subject in seen:
            raise ValueError(f"Row {index} repeats a participant")
        seen.add(subject)
        resolved.append(row.model_copy(update={"owner": subject}))
    return roster.model_copy(update={"assignments": resolved})


def import_roster(engine: Engine, roster: Roster) -> UUID:
    with engine.begin() as connection:
        return insert_roster(connection, roster)


def insert_roster(connection: Connection, roster: Roster) -> UUID:
    if roster.organization_id is not None:
        if not connection.scalar(text("SELECT organization_access(:org, :actor, true)"),
                                 {"org": roster.organization_id, "actor": roster.organizer}):
            raise PermissionError("You cannot create rounds in this organization")
        if roster.section_id and not connection.scalar(text("""
            SELECT 1 FROM academic_sections
            WHERE organization_id = :org AND id = :section FOR KEY SHARE
        """), {"org": roster.organization_id, "section": roster.section_id}):
            raise ValueError("Choose a section from this organization")
        roster = resolve_addresses(connection, roster)
        # Lock the relevant memberships until every assignment has been inserted.
        members = dict(connection.execute(text("""
            SELECT subject, role FROM organization_members
            WHERE organization_id = :org AND subject = ANY(:subjects)
            ORDER BY subject FOR SHARE
        """), {"org": roster.organization_id,
               "subjects": [roster.organizer, *(a.owner for a in roster.assignments)]}).tuples().all())
        if members.get(roster.organizer) not in ("admin", "organizer"):
            raise PermissionError("You cannot create rounds in this organization")
        if any(a.owner not in members for a in roster.assignments):
            raise ValueError("Every participant must belong to this organization")
    timed = [row.owner for row in roster.assignments if row.starts_at is not None]
    if timed:
        connection.execute(text("SELECT lock_calendars(:actors)"), {"actors": timed})
    return connection.execute(import_statement(roster)).scalar_one()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("roster", type=Path)
    args = parser.parse_args()
    try:
        roster = Roster.model_validate_json(args.roster.read_bytes())
    except ValidationError as error:
        issue = error.errors(include_input=False, include_context=False, include_url=False)[0]
        location = ".".join(map(str, issue["loc"])) or "roster"
        parser.error(f"{location}: {issue['msg']}")
    except OSError as error:
        parser.error(str(error))
    if not os.environ.get("DATABASE_URL"):
        parser.error("Set DATABASE_URL to a postgresql+psycopg URL")
    engine = create_engine(os.environ["DATABASE_URL"], hide_parameters=True)
    print(import_roster(engine, roster))
