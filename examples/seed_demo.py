"""Seed an empty local installation. Run from the project root with
docker compose exec -T api python - --apply < examples/seed_demo.py
Omit --apply to rehearse and roll back. Never run on a shared database.
"""
import argparse
import os
from datetime import datetime, timedelta
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy import Connection, text

from backend.app.preferences import ADD_RANKED, database
from backend.app.publication import PUBLISH, prepare
from backend.app.recurrence import Weekly
from backend.app.roster import Assignment, Roster, import_statement

ZONE = ZoneInfo("Asia/Kolkata")
STUDENTS = ["demo-asha", "demo-kabir", "demo-neha", "demo-omar", "demo-tara", "demo-ravi"]


def add_round(conn: Connection, roster: Roster, choices: list[list[int]]) -> UUID:
    rid = conn.execute(import_statement(roster)).scalar_one()
    seats = roster.assignments
    for seat, targets in zip(seats, choices, strict=True):
        for rank, index in enumerate(targets, 1):
            target = seats[index]
            conn.execute(ADD_RANKED, dict(rid=rid, owner=seat.owner, slot=target.slot,
                                          priority=1 if target.session_name else rank))
    return rid


def publish_sample(conn: Connection, rid: UUID, organizer: str, *, decline: bool) -> None:
    plan = prepare(conn, rid, organizer)
    conn.execute(PUBLISH, dict(rid=rid, owner=organizer, version=plan.version)).scalar_one()
    members = conn.execute(text("""
        SELECT proposal_id, owner FROM proposal_members WHERE round_id = :rid
    """), {"rid": rid}).all()
    for pid, actor in members:
        # Only simulated students vote. The signed-in account always decides for itself.
        if actor not in STUDENTS:
            continue
        choice = "decline" if decline and actor == STUDENTS[0] else "accept"
        result = conn.scalar(text("SELECT cast_vote(:pid, :actor, :choice)"),
                             dict(pid=pid, actor=actor, choice=choice))
        if result != "recorded":
            raise RuntimeError("Demo vote could not be recorded")


def seed(conn: Connection, organizer: str) -> None:
    if not organizer.isascii() or not organizer.isdecimal():
        raise ValueError("Configure exactly one Google organizer before seeding")
    conn.execute(text("LOCK TABLE rounds, organizations IN SHARE ROW EXCLUSIVE MODE NOWAIT"))
    if conn.scalar(text("SELECT EXISTS(TABLE rounds) OR EXISTS(TABLE organizations)")):
        raise ValueError("Demo requires an empty installation. Existing data left unchanged.")

    now = conn.scalar(text("SELECT clock_timestamp()")).astimezone(ZONE)
    # Start on a weekday at least four days away, keeping the response windows open.
    first = now.replace(hour=9, minute=0, second=0, microsecond=0) + timedelta(days=4)
    first += timedelta(days=(-first.weekday()) % 7)
    people = [organizer, *STUDENTS[:5]]
    closed = now - timedelta(hours=1)
    expiry = now + timedelta(days=3)

    def seats(start: datetime, minutes: int, owners: list[str]) -> list[Assignment]:
        duration = timedelta(minutes=minutes)
        result = []
        for i, owner in enumerate(owners):
            at = start + duration * i
            result.append(Assignment(owner=owner, slot=at.strftime("%H:%M"),
                                     starts_at=at, ends_at=at + duration))
        return result

    def event(title: str, kind: str, venue: str, note: str, assignments: list[Assignment],
              cutoff: datetime = closed, weekly: Weekly | None = None) -> Roster:
        return Roster(title="Demo · " + title, activity_type=kind, venue=venue, instructions=note,
                      organizer=organizer, time_zone=ZONE.key, request_cutoff=cutoff,
                      proposal_expiry=expiry, assignments=assignments, weekly=weekly)

    interviews = event("Placement interviews", "interview", "Placement cell, room 204",
                       "Two students have accepted the three-way swap. Review your new time before voting.",
                       seats(first, 20, people))
    rid = add_round(conn, interviews, [[1], [2], [0], [4], [5], [3]])
    publish_sample(conn, rid, organizer, decline=False)

    labs = []
    for i, owner in enumerate(people):
        batch = i // 2
        start = first + timedelta(days=1, hours=batch * 2)
        label = f"Batch {'ABC'[batch]} · {start:%H:%M}"
        labs.append(Assignment(owner=owner, slot=f"{label} · Seat {i % 2 + 1}", session_name=label,
                               starts_at=start, ends_at=start + timedelta(minutes=90)))
    lab = event("Database systems lab", "lab", "Computing lab 3",
                "Choose any batch you can attend for all four weeks. Each batch has two seats.",
                labs, now + timedelta(days=2), Weekly(weeks=4))
    add_round(conn, lab, [[], [4, 5], [0, 1], [4, 5], [0, 1], [2, 3]])

    workshop = event("Git clinic", "workshop", "Open source club, room 12",
                     "Save 10:00 or 11:00 as an alternative, then join the private market to see a match.",
                     seats(first + timedelta(days=2), 60, people), now + timedelta(days=1))
    market = add_round(conn, workshop, [[], [0], [0], [4], [3], []])
    conn.execute(text("INSERT INTO market_listings (round_id, owner) VALUES (:rid, :owner)"),
                 [dict(rid=market, owner=name) for name in people[1:5]])

    presentations = event("Capstone presentations", "presentation", "Seminar hall B",
                          "Compare the pair-first plan with two three-way rotations before publishing.",
                          seats(first + timedelta(days=3), 30, STUDENTS))
    plan = add_round(conn, presentations, [[1, 2], [0, 4], [3], [0], [5], [1]])
    prepare(conn, plan, organizer)

    viva = event("Operating systems viva", "viva", "Faculty block, room 16",
                 "One pair declined and kept their times. The other two pairs swapped.",
                 seats(first + timedelta(days=4), 15, people), closed - timedelta(hours=1))
    history = add_round(conn, viva, [[1], [0], [3], [2], [5], [4]])
    publish_sample(conn, history, organizer, decline=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    with database().begin() as connection:
        seed(connection, os.getenv("ORGANIZER_SUBJECTS", "").strip())
        if not args.apply:
            connection.rollback()
    print("Created five demo rounds." if args.apply else "Demo rehearsal rolled back.")
