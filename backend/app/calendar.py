"""Personal calendar exports contain only settled, timed assignments."""

import hashlib
import os
from datetime import datetime, timezone

from fastapi import APIRouter, HTTPException, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import text

from .preferences import User, database
from .recurrence import Meeting

router = APIRouter(prefix="/calendar")

FINAL_EVENTS = text("""
    SELECT r.id, r.title, r.venue, a.slot, s.starts_at, s.ends_at
    FROM assignments a
    JOIN rounds r ON r.id = a.round_id
    JOIN scheduled_meetings s USING (round_id, slot)
    WHERE a.owner = :owner AND organization_access(r.organization_id, :owner, false)
      AND r.phase = 'published'
      AND NOT EXISTS (SELECT FROM proposals p WHERE p.round_id = r.id AND p.state = 'pending')
    ORDER BY s.starts_at, r.id
""")


class Event(Meeting):
    id: str
    title: str
    venue: str
    slot: str


def final_events(owner: str) -> list[Event]:
    with database().connect() as conn:
        rows = conn.execute(FINAL_EVENTS, {"owner": owner}).mappings()
        events = []
        for row in rows:
            start = row["starts_at"].astimezone(timezone.utc).isoformat()
            key = f"{row['id']}:{start}:{owner}".encode()
            events.append(Event.model_validate({**row, "id": hashlib.sha256(key).hexdigest()}))
        return events


def escape(value: str) -> str:
    return (value.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,")
            .replace("\r\n", "\n").replace("\r", "\n").replace("\n", "\\n"))


def fold(line: str) -> str:
    # RFC 5545 section 3.1 counts UTF-8 octets, including the continuation space.
    parts = []
    current = ""
    size = 0
    for char in line:
        width = len(char.encode("utf-8"))
        if size + width > 75:
            parts.append(current)
            current, size = " ", 1
        current += char
        size += width
    return "\r\n".join([*parts, current])


def utc(value: datetime) -> str:
    return value.astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def ical(events: list[Event], stamp: datetime) -> str:
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//Slot Exchange//Student timetable//EN"]
    for item in events:
        lines.extend([
            "BEGIN:VEVENT", f"UID:{item.id}@slot-exchange.invalid", "DTSTAMP:" + utc(stamp),
            "DTSTART:" + utc(item.starts_at), "DTEND:" + utc(item.ends_at),
            "SUMMARY:" + escape(item.title), "LOCATION:" + escape(item.venue),
            "DESCRIPTION:" + escape(item.slot), "CLASS:PRIVATE", "STATUS:CONFIRMED", "END:VEVENT",
        ])
    lines.append("END:VCALENDAR")
    return "\r\n".join(map(fold, lines)) + "\r\n"


@router.get("/schedule.ics")
def download(owner: User) -> Response:
    events = final_events(owner)
    if not events:
        raise HTTPException(409, "No finalized events with times are available")
    return Response(ical(events, datetime.now(timezone.utc)), media_type="text/calendar", headers={
        "Cache-Control": "no-store", "Content-Disposition": 'attachment; filename="slot-exchange.ics"',
    })


class Calendar(BaseModel):
    subject: str
    client_id: str | None
    calendar_id: str | None
    events: list[Event]


class Destination(BaseModel):
    model_config = ConfigDict(extra="forbid")
    calendar_id: str = Field(pattern=r"^[a-zA-Z0-9_.-]+@group\.calendar\.google\.com$", max_length=255)


@router.get("")
def calendar(owner: User, response: Response) -> Calendar:
    response.headers["Cache-Control"] = "no-store"
    with database().connect() as conn:
        target = conn.scalar(text("SELECT calendar_id FROM personal_calendars WHERE subject = :owner"),
                             {"owner": owner})
    return Calendar(subject=owner, client_id=os.getenv("CALENDAR_CLIENT_ID") or None,
                    calendar_id=target, events=final_events(owner))


@router.put("/destination", status_code=204)
def remember(body: Destination, owner: User) -> None:
    with database().begin() as conn:
        saved = conn.scalar(text("""
            INSERT INTO personal_calendars (subject, calendar_id) VALUES (:owner, :target)
            ON CONFLICT (subject) DO UPDATE SET calendar_id = EXCLUDED.calendar_id
            WHERE personal_calendars.calendar_id = EXCLUDED.calendar_id RETURNING calendar_id
        """), {"owner": owner, "target": body.calendar_id})
        if not saved:
            raise HTTPException(409, "Another calendar is already connected. Refresh before syncing.")


@router.delete("/destination", status_code=204)
def forget(owner: User) -> None:
    with database().begin() as conn:
        conn.execute(text("DELETE FROM personal_calendars WHERE subject = :owner"), {"owner": owner})
