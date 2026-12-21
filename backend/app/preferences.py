import os
from collections.abc import Mapping
from datetime import datetime, timezone
from functools import lru_cache
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, ConfigDict, StrictBool, StrictInt
from sqlalchemy import Engine, create_engine, text

from .auth import can_create, current_user
from .limits import consume
from .recurrence import Meeting
from .roster import AcademicSection, Identifier, Roster, RoundContext, import_roster

router = APIRouter(prefix="/rounds")
User = Annotated[str, Depends(current_user)]


def pool_limits(workers: int) -> tuple[int, int]:
    """(pool_size, max_overflow) for one worker process.

    FastAPI serves sync handlers on 40 threads, so one worker may use 40 connections without queueing.
    Several workers share PostgreSQL's default limit of 100, so together they stay at or under 80.
    """
    each = max(2, min(40, 80 // max(1, workers)))
    return each // 2, each - each // 2


@lru_cache
def database() -> Engine:
    url = os.getenv("DATABASE_URL")
    if not url:
        raise HTTPException(503, "Round storage is not configured")
    size, overflow = pool_limits(int(os.getenv("WEB_CONCURRENCY", "1")))  # uvicorn also reads WEB_CONCURRENCY
    return create_engine(url, hide_parameters=True, pool_pre_ping=True, pool_timeout=3,
                         pool_size=size, max_overflow=overflow, connect_args={"connect_timeout": 3})


@router.post("/meetings")
def preview_meetings(roster: Roster, owner: User) -> dict[str, list[Meeting]]:
    if roster.organizer != owner:
        raise HTTPException(403, "Use your own organizer account")
    try:
        return roster.meetings()
    except ValueError as error:
        raise HTTPException(422, str(error)) from error


@router.post("", status_code=201)
def create_round(roster: Roster, owner: User) -> dict[str, UUID]:
    if roster.organizer != owner or (roster.organization_id is None and not can_create(owner)):
        raise HTTPException(403, "Only the assigned organizer can import a roster")
    if roster.request_cutoff <= datetime.now(timezone.utc):
        raise HTTPException(422, "Choose a future request cutoff")
    try:
        return {"round_id": import_roster(database(), roster)}
    except PermissionError as error:
        raise HTTPException(403, str(error)) from error
    except ValueError as error:
        raise HTTPException(422, str(error)) from error


class ExchangeRecord(BaseModel):
    original: str
    offered: str
    state: str
    decision: str | None
    voted_at: datetime | None


class Activity(BaseModel):
    id: UUID
    kind: str
    occurred_at: datetime
    unread: bool


class RoundSummary(RoundContext):
    academic: AcademicSection | None = None
    organization_name: str | None = None
    organization_id: UUID | None = None
    activity: list[Activity] = []
    exchange: ExchangeRecord | None = None
    choice_count: int = 0
    waitlisted: bool = False
    id: UUID
    title: str
    staff_role: str | None = None
    organizing: bool
    slot: str | None
    starts_at: datetime | None = None
    ends_at: datetime | None = None
    extra: list[Meeting] | None = None
    phase: str
    request_cutoff: datetime
    proposal_expiry: datetime
    time_zone: str


# Restrict the join itself so organizers see only their own slot, if assigned.
MY_ROUNDS = text("""
    SELECT r.id, academic_details(r.section_id) AS academic, r.organization_id, org.name AS organization_name, r.title,
           r.objective, r.activity_type, r.venue, r.instructions, a.slot, r.time_zone, s.starts_at, s.ends_at, extra_meetings(s.round_id, s.slot) AS extra,
           round_staff(r, :owner) IS NOT NULL AS organizing, round_staff(r, :owner) AS staff_role,
           r.request_cutoff, r.proposal_expiry,
           (SELECT count(DISTINCT coalesce(choice.session_name, choice.slot))
            FROM preferences pref JOIN slots choice USING (round_id, slot)
            WHERE pref.round_id=a.round_id AND pref.owner=a.owner) AS choice_count,
           EXISTS (SELECT FROM waitlist w WHERE w.round_id=a.round_id AND w.owner=a.owner
                   AND EXISTS (SELECT FROM proposals pending WHERE pending.round_id=r.id
                               AND pending.state='pending' AND pending.expires_at > statement_timestamp())) AS waitlisted,
           ARRAY(
               SELECT json_build_object(
                   'id', e.id, 'kind', e.kind, 'occurred_at', e.occurred_at,
                   'unread', e.read_at IS NULL AND CASE e.kind
                       WHEN 'assigned' THEN r.phase = 'open' AND statement_timestamp() < r.request_cutoff
                       WHEN 'offered' THEN p.state = 'pending' AND v.decision IS NULL
                           AND NOT proposal_expired(statement_timestamp(), p.expires_at)
                       ELSE true END)
               FROM round_activity e
               WHERE e.round_id = a.round_id AND e.owner = a.owner
               ORDER BY e.occurred_at DESC, e.id
           ) AS activity,
           CASE WHEN p.id IS NOT NULL THEN json_build_object(
               'original', m.original_slot, 'offered', m.offered_slot,
               'decision', v.decision, 'voted_at', v.voted_at,
               'state', CASE WHEN p.state = 'pending' AND proposal_expired(statement_timestamp(), p.expires_at)
                             THEN 'expired' ELSE p.state END
           ) END AS exchange,
           CASE WHEN r.phase = 'open' AND r.request_cutoff <= statement_timestamp()
                THEN 'closed' ELSE r.phase END AS phase
    FROM rounds r
    LEFT JOIN organizations org ON org.id = r.organization_id
    LEFT JOIN assignments a ON a.round_id = r.id AND a.owner = :owner
    LEFT JOIN slots s ON s.round_id = a.round_id AND s.slot = a.slot
    LEFT JOIN LATERAL (
        SELECT member.* FROM proposal_members member JOIN proposals offer ON offer.id=member.proposal_id
        WHERE member.round_id=a.round_id AND member.owner=a.owner ORDER BY offer.cycle_number DESC LIMIT 1
    ) m ON true
    LEFT JOIN proposals p ON p.id = m.proposal_id AND r.phase = 'published'
    LEFT JOIN votes v ON v.proposal_id = p.id AND v.owner = a.owner
    WHERE (round_staff(r, :owner) IS NOT NULL)
       OR (a.owner IS NOT NULL AND organization_access(r.organization_id, :owner, false))
    ORDER BY r.request_cutoff DESC, r.id
""")


@router.get("")
def my_rounds(owner: User, response: Response) -> list[RoundSummary]:
    response.headers["Cache-Control"] = "no-store"
    with database().connect() as connection:
        rows = connection.execute(MY_ROUNDS, {"owner": owner}).mappings()
        return [RoundSummary.model_validate(row) for row in rows]


MARK_READ = text("""
    UPDATE round_activity SET read_at = statement_timestamp()
    WHERE id = :event_id AND owner = :owner AND read_at IS NULL
      AND EXISTS (SELECT 1 FROM rounds r WHERE r.id = round_activity.round_id
                  AND organization_access(r.organization_id, :owner, false))
""")


@router.put("/activity/{event_id}/read", status_code=204)
def mark_read(event_id: UUID, owner: User) -> None:
    # A late acknowledgement must never dismiss a newer event for the same round.
    with database().begin() as connection:
        connection.execute(MARK_READ, {"event_id": event_id, "owner": owner})


class Choices(BaseModel):
    model_config = ConfigDict(extra="forbid")
    accepts: list[Identifier]
    pair_only: StrictBool = False
    ranks: dict[str, StrictInt] = {}


class Offer(BaseModel):
    replacement: bool = False
    state: str
    decision: str | None
    remaining: int
    proposal_id: UUID
    offered_slot: str
    expires_at: datetime


class SlotTime(Meeting):
    extra: list[Meeting] | None = None


class PersonalRound(Choices, RoundContext):
    team: str | None = None
    team_size: int = 1
    can_wait: bool = False
    waiting: bool = False
    queue_position: int | None = None
    times: dict[str, SlotTime] = {}
    conflicts: list[str] = []
    sessions: dict[str, str] = {}
    academic: AcademicSection | None = None
    title: str
    cancelled: bool = False
    published: bool
    unmatched_reason: Literal["no_choices", "conflict", "overlap", "no_cycle", "unproved"] | None = None
    offer: Offer | None
    slot: str
    available: list[str]
    request_cutoff: datetime
    time_zone: str
    editable: bool


PERSONAL = text("""
    SELECT EXISTS (SELECT FROM waitlist w WHERE w.round_id=r.id AND w.owner=a.owner) AS waiting,
           (SELECT 1 + (SELECT count(*) FROM waitlist ahead
                         WHERE ahead.round_id=w.round_id AND ahead.ticket < w.ticket)
            FROM waitlist w WHERE w.round_id=r.id AND w.owner=a.owner) AS queue_position,
           r.phase='published' AND NOT r.requires_faculty AND a.team IS NULL
           AND EXISTS (SELECT FROM preferences pref WHERE pref.round_id=r.id AND pref.owner=a.owner)
           AND NOT EXISTS (SELECT FROM proposal_members m WHERE m.round_id=r.id AND m.owner=a.owner)
           AND EXISTS (SELECT FROM proposals p WHERE p.round_id=r.id AND p.state='pending'
                       AND clock_timestamp() < p.expires_at) AS can_wait,
           a.team, CASE WHEN a.team IS NULL THEN 1 ELSE
            (SELECT count(*) FROM assignments t WHERE t.round_id = r.id AND t.team = a.team) END AS team_size,
           academic_details(r.section_id) AS academic, r.title, r.objective, r.activity_type, r.venue, r.instructions, a.slot, r.request_cutoff, r.time_zone,
           r.phase, clock_timestamp() AS checked_at,
           CASE WHEN r.phase='published' THEN r.frozen_plan->'unmatched'->>a.owner END AS reason,
           (SELECT json_build_object('proposal_id', m.proposal_id,
                     'replacement', proposal.replaces IS NOT NULL, 'offered_slot', m.offered_slot, 'expires_at', proposal.expires_at,
                     'state', CASE WHEN proposal.state = 'pending'
                         AND proposal_expired(clock_timestamp(), proposal.expires_at) THEN 'expired'
                         ELSE proposal.state END,
                     'decision', v.decision,
                     'remaining', (SELECT count(*) FROM proposal_members member
                         LEFT JOIN votes response USING (proposal_id, owner)
                         WHERE member.proposal_id = proposal.id AND response.owner IS NULL))
            FROM proposal_members m JOIN proposals proposal ON proposal.id = m.proposal_id
            LEFT JOIN votes v ON v.proposal_id = m.proposal_id AND v.owner = m.owner
            WHERE m.round_id = r.id AND m.owner = a.owner AND r.phase = 'published' ORDER BY proposal.cycle_number DESC LIMIT 1) AS offer,
           (SELECT json_object_agg(s.slot, s.session_name) FROM slots s
            WHERE s.round_id = r.id AND s.session_name IS NOT NULL) AS sessions,
           (SELECT json_object_agg(s.slot, json_build_object('starts_at', s.starts_at, 'ends_at', s.ends_at,
                    'extra', extra_meetings(s.round_id, s.slot)))
            FROM slots s WHERE s.round_id = r.id AND s.starts_at IS NOT NULL) AS times,
           -- slot_conflicts compares against the student's other rounds. Skip its per-slot calls when there are none.
           CASE WHEN EXISTS (SELECT FROM assignments other WHERE other.owner = a.owner AND other.round_id <> r.id)
                THEN ARRAY(SELECT s.slot FROM slots s
                           WHERE s.round_id = r.id AND s.slot <> a.slot AND slot_conflicts(r.id, a.owner, s.slot)
                           ORDER BY s.slot)
                ELSE ARRAY[]::text[] END AS conflicts,
           ARRAY(SELECT s.slot FROM slots s
                 WHERE s.round_id = r.id AND s.slot <> a.slot
                   AND (s.session_name IS NULL OR s.session_name IS DISTINCT FROM current_seat.session_name)
                 ORDER BY s.slot) AS available,
           EXISTS (SELECT FROM preferences p WHERE p.round_id = r.id AND p.owner = a.owner AND p.pair_only) AS pair_only,
           (SELECT json_object_agg(p.slot, p.priority) FROM preferences p
            WHERE p.round_id = r.id AND p.owner = a.owner AND p.priority IS NOT NULL) AS ranks,
           ARRAY(SELECT p.slot FROM preferences p
                 WHERE p.round_id = r.id AND p.owner = a.owner ORDER BY p.priority, p.slot) AS accepts
    FROM assignments a JOIN rounds r ON r.id = a.round_id
    JOIN slots current_seat ON current_seat.round_id = a.round_id AND current_seat.slot = a.slot
    WHERE a.round_id = :rid AND a.owner = :owner AND organization_access(r.organization_id, :owner, false)
""")

# A shared lock keeps a freeze (which takes FOR UPDATE) out while any save is running, but lets
# different students save at the same time.
LOCK = text("""
    SELECT r.id FROM rounds r JOIN assignments a ON a.round_id = r.id
    WHERE r.id = :rid AND a.owner = :owner
      AND organization_access(r.organization_id, :owner, false) FOR SHARE OF r
""")
# Two saves by the same student must not interleave their delete and insert.
LOCK_SEAT = text("SELECT 1 FROM assignments WHERE round_id = :rid AND owner = :owner FOR UPDATE")
CLEAR = text("DELETE FROM preferences WHERE round_id = :rid AND owner = :owner")
ADD_DIRECT = text("""
    INSERT INTO preferences (round_id, owner, slot, priority, pair_only)
    VALUES (:rid, :owner, :slot, :priority, true)
""")
ADD_RANKED = text("""
    INSERT INTO preferences (round_id, owner, slot, priority) VALUES (:rid, :owner, :slot, :priority)
""")
ADD = text("INSERT INTO preferences (round_id, owner, slot) VALUES (:rid, :owner, :slot)")


def editable(row: Mapping) -> bool:
    return row["phase"] == "open" and row["checked_at"] < row["request_cutoff"]


@router.get("/{round_id}/me")
def read_preferences(round_id: UUID, owner: User, response: Response) -> PersonalRound:
    response.headers["Cache-Control"] = "no-store"
    return personal_round(round_id, owner)


def personal_round(round_id: UUID, owner: str) -> PersonalRound:
    with database().connect() as connection:
        row = connection.execute(PERSONAL, {"rid": round_id, "owner": owner}).mappings().one_or_none()
    if row is None:
        raise HTTPException(403, "You are not a participant in this round")
    # The snapshot describes initial matching. A replacement supersedes it.
    reason = row.get("reason") if row["phase"] == "published" and not row["offer"] else None
    if reason == "filtered":
        reason = "conflict" if row["accepts"] else "no_choices"
    return PersonalRound(
        unmatched_reason=reason if reason in ("no_choices", "conflict", "overlap", "no_cycle", "unproved") else None,
        can_wait=row.get("can_wait", False), waiting=row.get("waiting", False),
        queue_position=row.get("queue_position"),
        team=row.get("team"), team_size=row.get("team_size", 1),
        sessions=row.get("sessions") or {},
        pair_only=row.get("pair_only", False), ranks=row.get("ranks") or {},
        conflicts=row.get("conflicts", []), times=row.get("times") or {}, academic=row.get("academic"),
        objective=row.get("objective", "satisfaction"), activity_type=row.get("activity_type", "interview"),
        venue=row.get("venue", ""), instructions=row.get("instructions", ""),
        title=row["title"], cancelled=row["phase"] == "cancelled",
        published=row["phase"] == "published", offer=row["offer"],
        slot=row["slot"], available=row["available"], accepts=row["accepts"],
        request_cutoff=row["request_cutoff"], time_zone=row["time_zone"], editable=editable(row),
    )


@router.put("/{round_id}/me/preferences", status_code=204)
def save_preferences(round_id: UUID, choices: Choices, owner: User) -> None:
    consume(database(), owner, "preferences")
    params = {"rid": round_id, "owner": owner}
    with database().begin() as connection:
        # Check the database clock after waiting for any edit or freeze to finish.
        if connection.execute(LOCK, params).scalar_one_or_none() is None:
            raise HTTPException(403, "You are not a participant in this round")
        row = connection.execute(PERSONAL, params).mappings().one()
        if not editable(row):
            raise HTTPException(409, "Preference changes are closed")
        targets = set(choices.accepts)
        if len(targets) != len(choices.accepts):
            raise HTTPException(422, "Duplicate choice")
        if not targets.issubset(row["available"]):
            raise HTTPException(422, "Choose another slot in this round")
        sessions = row.get("sessions") or {}
        selected = {sessions[slot] for slot in targets if slot in sessions}
        if any(name in selected and seat not in targets for seat, name in sessions.items()):
            raise HTTPException(422, "Select the entire session, including all of its seats")
        if choices.ranks:
            if row.get("objective") == "participation":
                raise HTTPException(422, "Ranking is disabled for this round")
            grouped = {sessions.get(slot, slot) for slot in targets}
            if set(choices.ranks) != targets or set(choices.ranks.values()) != set(range(1, len(grouped) + 1)):
                raise HTTPException(422, "Rank every selected option once, starting at 1")
            for name in selected:
                if len({rank for slot, rank in choices.ranks.items() if sessions[slot] == name}) != 1:
                    raise HTTPException(422, "Seats in one session must have the same rank")
        if targets.intersection(row.get("conflicts", [])):
            raise HTTPException(409, "A selected slot overlaps another assignment. Review your choices.")
        connection.execute(LOCK_SEAT, params)
        connection.execute(CLEAR, params)
        if choices.pair_only and choices.accepts:
            connection.execute(ADD_DIRECT, [dict(params, slot=slot, priority=choices.ranks.get(slot))
                                            for slot in choices.accepts])
        elif choices.ranks:
            connection.execute(ADD_RANKED, [dict(params, slot=slot, priority=rank)
                                            for slot, rank in choices.ranks.items()])
        elif choices.accepts:
            connection.execute(ADD, [dict(params, slot=slot) for slot in choices.accepts])
