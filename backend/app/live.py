import asyncio
import csv
from datetime import datetime, timezone
from contextlib import suppress
from io import StringIO
from collections.abc import Callable
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException, Response, WebSocket, WebSocketDisconnect
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field, computed_field
from sqlalchemy import text

from .auth import subject
from .signals import signals, topics
from .incremental import match_round
from .market import supported_cycles
from .notifications import inbox_version
from .publication import ROSTER
from .recurrence import Meeting
from .roster import AcademicSection, Assignment, RoundContext
from .preferences import User, database, personal_round

router = APIRouter(prefix="/rounds")
CHECK_INTERVAL = 2

STATUS = text("""
    SELECT r.objective, r.requires_faculty, r.snapshot_version,
        CASE WHEN r.phase='open' AND r.organizer=:owner THEN
            (SELECT json_build_object('state', j.state, 'generation', j.generation, 'attempts', j.attempts)
             FROM preview_jobs j WHERE j.round_id=r.id AND j.version=r.snapshot_version)
        END AS preview_job,
        EXISTS (SELECT FROM faculty_reviews f WHERE f.round_id = r.id AND f.version = r.snapshot_version) AS approved,
        CASE WHEN r.requires_faculty AND r.phase = 'frozen' AND round_staff(r, :owner) = 'faculty'
            AND NOT EXISTS (SELECT FROM assignments WHERE round_id = r.id AND owner = :owner)
        THEN ARRAY(
            SELECT jsonb_path_query_array(cycle, '$[*].original')
            FROM jsonb_array_elements(r.frozen_plan->'cycles') AS t(cycle)
        ) END AS review_slots,
        round_staff(r, :owner) AS staff_role, academic_details(r.section_id) AS academic, r.phase, r.title, r.activity_type, r.venue, r.instructions, r.request_cutoff, r.proposal_expiry, r.time_zone,
        CASE WHEN statement_timestamp() < r.request_cutoff THEN 'collecting'
             WHEN statement_timestamp() >= r.proposal_expiry THEN 'expired'
             ELSE 'ready' END AS publication_window,
        (SELECT json_agg(json_build_object('owner', a.owner, 'slot', a.slot, 'team', a.team,
                    'starts_at', s.starts_at, 'ends_at', s.ends_at, 'session_name', s.session_name,
                    'extra', extra_meetings(s.round_id, s.slot)) ORDER BY a.slot)
         FROM assignments a JOIN slots s USING (round_id, slot) WHERE a.round_id = r.id) AS assignments,
        (SELECT count(DISTINCT owner) FROM preferences WHERE round_id = r.id) AS participating,
        r.phase = 'published' AND NOT EXISTS (
            SELECT 1 FROM proposals WHERE round_id = r.id AND state = 'pending'
        ) AS finalized,
        ARRAY(
            SELECT json_build_object(
                'number', p.cycle_number,
                'replaces', (SELECT prior.cycle_number FROM proposals prior WHERE prior.id=p.replaces),
                'state', CASE WHEN p.state = 'pending' AND proposal_expired(statement_timestamp(), p.expires_at)
                              THEN 'expired' ELSE p.state END,
                'slots', array_agg(m.original_slot ORDER BY m.original_slot),
                'responses', count(v.owner)
            )
            FROM proposals p JOIN proposal_members m ON m.proposal_id = p.id
            LEFT JOIN votes v ON v.proposal_id = p.id AND v.owner = m.owner
            WHERE p.round_id = r.id GROUP BY p.id ORDER BY p.cycle_number
        ) AS exchanges
    FROM rounds r WHERE r.id = :rid AND round_staff(r, :owner) IS NOT NULL
""")


class ExchangeStatus(BaseModel):
    replaces: int | None = None
    number: int
    state: Literal["pending", "confirmed", "expired", "declined", "invalidated"]
    slots: list[str]
    responses: int


class ScheduledAssignment(Assignment):
    extra: list[Meeting] | None = Field(default=None, exclude_if=lambda value: not value)


class PreviewJob(BaseModel):
    state: str
    generation: int
    attempts: int


class RoundStatus(RoundContext):
    preview_job: PreviewJob | None = None
    staff_role: Literal["owner", "faculty", "coordinator"] = "owner"
    academic: AcademicSection | None = None
    publication_window: Literal["collecting", "ready", "expired"]
    title: str
    request_cutoff: datetime
    proposal_expiry: datetime
    time_zone: str
    assignments: list[ScheduledAssignment]
    participating: int
    requires_faculty: bool = False
    approved: bool = False
    snapshot_version: int = 0
    review_slots: list[list[str]] | None = None
    projected_people: int | None = None
    projected_upper_bound: int | None = None
    phase: str
    finalized: bool
    exchanges: list[ExchangeStatus]

    @computed_field
    @property
    def cycles(self) -> list[str]:
        return [exchange.state for exchange in self.exchanges]


def organizer_status(round_id: UUID, owner: str) -> RoundStatus:
    with database().connect() as connection:
        connection.execution_options(isolation_level="REPEATABLE READ")
        row = connection.execute(STATUS, {"rid": round_id, "owner": owner}).mappings().one_or_none()
        if row is None:
            raise HTTPException(403, "You do not have access to this round’s progress")
        current = RoundStatus.model_validate(row)
        if current.staff_role != "owner" or current.phase != "open" or current.publication_window == "expired":
            return current
        rows = [dict(record) for record in connection.execute(ROSTER, {"rid": round_id}).mappings()]
        supported = supported_cycles(connection, round_id)
    plans = match_round(round_id, rows, supported, current.objective)
    current.projected_people = sum(map(len, plans.selected))
    current.projected_upper_bound = plans.upper_bound
    return current


@router.get("/{round_id}/status")
def status(round_id: UUID, owner: User, response: Response) -> RoundStatus:
    response.headers["Cache-Control"] = "no-store"
    return organizer_status(round_id, owner)


def csv_cell(value: str) -> str:
    # Spreadsheet programs may interpret user-supplied labels as formulas.
    if value.lstrip().startswith(("=", "+", "-", "@")) or value.startswith(("\t", "\r", "\n")):
        return "'" + value
    return value


@router.get("/{round_id}/schedule.csv")
def schedule(round_id: UUID, owner: User) -> Response:
    # Read readiness and assignments from the same authorized database snapshot.
    current = organizer_status(round_id, owner)
    if current.staff_role == "faculty":
        raise HTTPException(403, "Only the organizer or a section coordinator can export schedules")
    if not current.finalized:
        raise HTTPException(409, "The schedule is still being finalized")
    output = StringIO(newline="")
    writer = csv.writer(output)
    writer.writerow(["owner", "slot"])
    for row in current.assignments:
        writer.writerow([csv_cell(row.owner), csv_cell(row.slot)])
    return Response(output.getvalue(), media_type="text/csv", headers={
        "Content-Disposition": f'attachment; filename="schedule-{round_id}.csv"',
        "Cache-Control": "no-store",
    })


@router.websocket("/{round_id}/events/{view}")
async def events(socket: WebSocket, round_id: UUID, view: Literal["me", "status"]) -> None:
    load = personal_round if view == "me" else organizer_status
    await stream(socket, lambda owner: load(round_id, owner), str(round_id), view == "me")


@router.websocket("/events/inbox")
async def inbox(socket: WebSocket) -> None:
    await stream(socket, inbox_version)


async def stream(socket: WebSocket, load: Callable[[str], object], rid: str | None = None, personal: bool = False) -> None:
    if socket.headers.get("origin") != f"https://{socket.headers.get('host')}":
        await socket.close(code=1008)
        return
    owner = subject(socket)
    if not owner:
        await socket.close(code=1008)
        return
    subscriptions = topics(owner, rid, personal)
    changed = asyncio.Event()
    for topic in subscriptions:
        signals.views[topic].add(changed)
    previous = None
    receiver = None
    try:
        while True:
            changed.clear()
            owner = subject(socket)
            if not owner:
                await socket.close(code=1008)
                return
            # Each read releases its connection before waiting. Compare only the
            # authorized view, so unrelated votes cannot trigger a notification.
            current = await run_in_threadpool(load, owner)
            if personal and getattr(current, "offer", None) and "waiting-" + rid in subscriptions:
                # Once offered a seat, this student cannot join the waitlist.
                subscriptions.remove("waiting-" + rid)
                signals.views["waiting-" + rid].discard(changed)
                if not signals.views["waiting-" + rid]:
                    del signals.views["waiting-" + rid]
            if previous is None:
                await socket.accept()
                receiver = asyncio.create_task(socket.receive())
            if current != previous:
                await socket.send_text("refresh")
                previous = current
            # Time alone can close a window without producing a database write.
            now = datetime.now(timezone.utc)
            deadlines = [getattr(current, "request_cutoff", None), getattr(current, "proposal_expiry", None),
                         getattr(getattr(current, "offer", None), "expires_at", None)]
            delay = min([60 if signals.connected else CHECK_INTERVAL] +
                        [(d - now).total_seconds() + .05 for d in deadlines if d and d > now])
            wake = asyncio.create_task(changed.wait())
            try:
                done, _ = await asyncio.wait([receiver, wake], timeout=delay, return_when=asyncio.FIRST_COMPLETED)
                if receiver in done:
                    if receiver.result()["type"] != "websocket.disconnect":
                        await socket.close(code=1008)
                    return
                if wake in done:
                    await asyncio.sleep(.15)  # coalesce bursts before reloading
            finally:
                wake.cancel()
    except HTTPException:
        await socket.close(code=1008)
    except WebSocketDisconnect:
        return
    finally:
        for topic in subscriptions:
            signals.views[topic].discard(changed)
            if not signals.views[topic]:
                del signals.views[topic]
        if receiver:
            receiver.cancel()
            with suppress(asyncio.CancelledError, WebSocketDisconnect):
                await receiver
