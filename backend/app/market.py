"""Private, nonbinding pair offers and three-way counteroffers before freeze."""

from typing import Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException, Response
from pydantic import BaseModel, ConfigDict
from sqlalchemy import Connection, text

from .preferences import LOCK, User, database

router = APIRouter(prefix="/rounds")
PATH = "/{rid}/market"


class Action(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: Literal["join", "leave", "offer", "counter", "support", "dismiss"]
    listing: UUID | None = None
    offer: UUID | None = None


def read_board(conn: Connection, rid: UUID):
    entries = conn.execute(text("""
        SELECT l.id, a.owner, a.slot,
          EXISTS (SELECT FROM preferences p WHERE p.round_id = a.round_id AND p.owner = a.owner AND p.pair_only) AS direct,
          ARRAY(
            SELECT p.slot FROM preferences p WHERE p.round_id = a.round_id AND p.owner = a.owner
              AND NOT slot_conflicts(a.round_id, a.owner, p.slot)
        ) AS wants
        FROM market_listings l JOIN assignments a USING (round_id, owner)
        JOIN rounds r ON r.id = a.round_id
        WHERE l.round_id = :rid AND organization_access(r.organization_id, a.owner, false)
        ORDER BY a.slot
    """), {"rid": rid}).mappings()
    listings = {row["id"]: row for row in entries}
    offers = {}
    for row in conn.execute(text("""
        SELECT o.* FROM market_offers o JOIN market_listings l ON l.id = o.first_id
        WHERE l.round_id = :rid ORDER BY o.id
    """), {"rid": rid}).mappings():
        ids = [row["first_id"], row["second_id"]]
        if row["third_id"]:
            ids.append(row["third_id"])
        if all(i in listings for i in ids) and all(
            listings[b]["slot"] in listings[a]["wants"] for a, b in zip(ids, ids[1:] + ids[:1])
        ):
            offers[row["id"]] = (ids, row["approved"])
    return listings, offers


def supported_cycles(conn: Connection, rid: UUID) -> set[tuple[str, ...]]:
    listings, offers = read_board(conn, rid)
    cycles = set()
    for ids, approved in offers.values():
        if set(ids) == set(approved):
            names = [listings[i]["owner"] for i in ids]
            start = names.index(min(names))
            cycles.add(tuple(names[start:] + names[:start]))
    return cycles


def authorize(conn, rid, owner):
    params = {"rid": rid, "owner": owner}
    if not conn.scalar(LOCK, params):
        raise HTTPException(403, "Only assigned students can open this market")
    if not conn.scalar(text("""
        SELECT phase = 'open' AND request_cutoff > clock_timestamp() FROM rounds WHERE id = :rid
    """), params):
        raise HTTPException(409, "This market is closed")
    if conn.scalar(text("SELECT team FROM assignments WHERE round_id = :rid AND owner = :owner"), params):
        raise HTTPException(409, "Team rounds use whole-team matching")


def partners(listings, first, last):
    return [{"listing": key, "slot": row["slot"]} for key, row in listings.items()
            if (first == last or not any(listings[i]["direct"] for i in (first, last, key)))
            and key not in (first, last) and row["slot"] in listings[first]["wants"]
            and listings[last]["slot"] in row["wants"]]


@router.get(PATH)
def market(rid: UUID, owner: User, response: Response) -> dict:
    response.headers["Cache-Control"] = "no-store"
    with database().begin() as conn:
        authorize(conn, rid, owner)
        listings, offers = read_board(conn, rid)
        me = next((key for key, row in listings.items() if row["owner"] == owner), None)
        if not me:
            return {"joined": False}
        visible = []
        for key, (ids, approved) in offers.items():
            if me not in ids:
                continue
            target = ids[(ids.index(me) + 1) % len(ids)]
            visible.append({
                "id": key, "slot": listings[target]["slot"], "size": len(ids),
                "supported": me in approved, "count": len(approved),
                "alternatives": partners(listings, me, ids[0]) if len(ids) == 2 and me == ids[1]
                and me not in approved else [],
            })
        return {"joined": True, "matches": partners(listings, me, me), "offers": visible}


@router.post(PATH, status_code=204)
def respond(rid: UUID, body: Action, owner: User) -> None:
    params = {"rid": rid, "owner": owner}
    stale = HTTPException(409, "This option is no longer available. Review the updated market.")
    with database().begin() as conn:
        authorize(conn, rid, owner)
        if body.action == "join":
            if not conn.scalar(text("""
                SELECT 1 FROM preferences WHERE round_id = :rid AND owner = :owner LIMIT 1
            """), params):
                raise HTTPException(409, "Save your choices before joining")
            conn.execute(text("""
                INSERT INTO market_listings (round_id, owner) VALUES (:rid, :owner) ON CONFLICT DO NOTHING
            """), params)
            return
        if body.action == "leave":
            conn.execute(text("DELETE FROM market_listings WHERE round_id = :rid AND owner = :owner"), params)
            return
        listings, offers = read_board(conn, rid)
        me = next((key for key, row in listings.items() if row["owner"] == owner), None)
        if not me:
            raise stale
        if body.action == "offer":
            if body.listing not in {p["listing"] for p in partners(listings, me, me)}:
                raise stale
            if any({me, body.listing}.issubset(ids) for ids, _ in offers.values()):
                raise HTTPException(409, "There is already an offer involving these slots")
            conn.execute(text("""
                INSERT INTO market_offers (first_id, second_id, approved) VALUES (:me, :target, ARRAY[:me])
            """), {"me": me, "target": body.listing})
            return
        if body.offer not in offers:
            raise stale
        ids, approved = offers[body.offer]
        if me not in ids:
            raise stale
        if body.action == "counter":
            if len(ids) != 2 or me != ids[1] or me in approved or body.listing not in {
                p["listing"] for p in partners(listings, me, ids[0])
            }:
                raise stale
            # Replacement has a new ID. Prior support cannot carry across changed terms.
            conn.execute(text("""
                INSERT INTO market_offers (first_id, second_id, third_id, approved)
                VALUES (:first, :me, :third, ARRAY[:me])
            """), {"first": ids[0], "me": me, "third": body.listing})
        if body.action == "support":
            if me not in approved:
                conn.execute(text("UPDATE market_offers SET approved = array_append(approved, :me) WHERE id = :id"),
                             {"me": me, "id": body.offer})
        else:
            conn.execute(text("DELETE FROM market_offers WHERE id = :id"), {"id": body.offer})
