import json
from uuid import UUID

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, StrictInt
from sqlalchemy import Connection, text

from .cycles import find_cycles
from .incremental import match_round
from .planner import Plans
from .bounded import live_plans
from .market import supported_cycles
from .preferences import User, database
from .rounds import Participant
from .telemetry import planner_span

router = APIRouter(prefix="/rounds")

LOCK = text("""
    SELECT phase, objective, snapshot_version, frozen_plan, requires_faculty
    FROM rounds WHERE id = :rid AND organizer = :owner
      AND organization_access(organization_id, :owner, true) FOR UPDATE
""")
READ_PLAN = text("""
    SELECT phase, objective, snapshot_version, frozen_plan,
           request_cutoff <= statement_timestamp() AND statement_timestamp() < proposal_expiry AS ready
    FROM rounds WHERE id=:rid AND organizer=:owner
      AND organization_access(organization_id, :owner, true)
""")
CANCEL = text("""
    WITH cancelled AS (
        UPDATE rounds SET phase = 'cancelled'
        WHERE id = :rid AND organizer = :owner AND phase IN ('open', 'frozen')
        RETURNING id
    ), notices AS (
        INSERT INTO round_activity (round_id, owner, kind)
        SELECT a.round_id, a.owner, 'cancelled'
        FROM assignments a JOIN cancelled c ON c.id = a.round_id
    )
    SELECT id FROM cancelled
""")
ROSTER = text("""
    SELECT a.owner, a.slot, a.team, ARRAY(
        SELECT p.slot FROM preferences p
        WHERE p.round_id = a.round_id AND p.owner = a.owner
          AND organization_access(r.organization_id, a.owner, false)
          AND NOT slot_conflicts(a.round_id, a.owner, p.slot) ORDER BY p.slot
    ) AS accepts,
    EXISTS (SELECT FROM preferences p WHERE p.round_id = a.round_id AND p.owner = a.owner AND p.pair_only) AS pair_only,
    (SELECT json_object_agg(p.slot, p.priority)
     FROM preferences p WHERE p.round_id = a.round_id AND p.owner = a.owner
       AND p.priority IS NOT NULL) AS ranks
    FROM assignments a JOIN rounds r ON r.id = a.round_id WHERE a.round_id = :rid ORDER BY a.owner
""")
FREEZE = text("""
    UPDATE rounds SET phase = 'frozen', snapshot_version = snapshot_version + 1,
        frozen_plan = CAST(:plan AS jsonb)
    WHERE id = :rid AND organizer = :owner AND phase = 'open'
      AND request_cutoff <= clock_timestamp() AND clock_timestamp() < proposal_expiry
    RETURNING snapshot_version
""")
# Only the transaction that changes the phase gets rows from RETURNING.
PUBLISH = text("""
    WITH published AS (
        UPDATE rounds SET phase = 'published'
        WHERE id = :rid AND organizer = :owner AND phase = 'frozen'
          AND snapshot_version = :version AND clock_timestamp() < proposal_expiry
        RETURNING id, snapshot_version, proposal_expiry, frozen_plan
    ), cycles AS (
        SELECT id, snapshot_version, proposal_expiry, n, members
        FROM published, jsonb_array_elements(frozen_plan->'cycles')
            WITH ORDINALITY AS c(members, n)
    ), created AS (
        INSERT INTO proposals (round_id, snapshot_version, cycle_number, expires_at)
        SELECT id, snapshot_version, n, proposal_expiry FROM cycles
        RETURNING id, round_id, cycle_number
    ), offers AS (
        INSERT INTO proposal_members (round_id, proposal_id, owner, original_slot, offered_slot)
        SELECT p.round_id, p.id, m.owner, m.original, m.offered
        FROM created p JOIN cycles c ON c.n = p.cycle_number
        CROSS JOIN LATERAL jsonb_to_recordset(c.members)
            AS m(owner text, original text, offered text)
    )
    SELECT id FROM published
""")


class Version(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version: StrictInt


class Summary(BaseModel):
    version: int
    published: bool
    upper_bound: int
    stop: str
    greedy_count: int
    greedy_slot_cycles: list[list[str]] | None
    slot_cycles: list[list[str]]


def snapshot(rows: list[Participant], supported: set[tuple[str, ...]] | None = None) -> dict:
    return serialize_plan(rows, live_plans(rows, supported or set()))


def serialize_plan(rows: list[Participant], plans: Plans) -> dict:
    slots = {row["owner"]: row["slot"] for row in rows}
    eligible = plans.eligible if plans.eligible is not None else {o for c in find_cycles(rows) for o in c}
    selected = {owner for cycle in plans.selected for owner in cycle}
    return {
        "upper_bound": plans.upper_bound if plans.upper_bound is not None else len(selected),
        "stop": plans.stop,
        "unmatched": {
            row["owner"]: ("filtered" if not row["accepts"] else
                           "unproved" if plans.stop != "proved" else
                           "overlap" if row["owner"] in eligible else "no_cycle")
            for row in rows if row["owner"] not in selected
        },
        "greedy_slot_cycles": [[slots[owner] for owner in cycle] for cycle in plans.greedy],
        "greedy_count": sum(map(len, plans.greedy)),
        "cycles": [
            [
                {"owner": owner, "original": slots[owner], "offered": slots[donor]}
                for owner, donor in zip(cycle, cycle[1:] + cycle[:1])
            ]
            for cycle in plans.selected
        ],
    }


@router.post("/{round_id}/cancel", status_code=204)
def cancel(round_id: UUID, owner: User) -> None:
    params = {"rid": round_id, "owner": owner}
    with database().begin() as conn:
        row = conn.execute(LOCK, params).mappings().one_or_none()
        if row is None:
            raise HTTPException(403, "Only this round’s organizer can cancel it")
        if row["phase"] == "cancelled":
            return
        if conn.execute(CANCEL, params).scalar_one_or_none() is None:
            raise HTTPException(409, "Published rounds cannot be cancelled")


@router.post("/{round_id}/plan")
def plan(round_id: UUID, owner: User) -> Summary:
    with database().begin() as conn:
        return prepare(conn, round_id, owner)


def inputs(conn, params):
    rows = [dict(record) for record in conn.execute(ROSTER, params).mappings()]
    return rows, supported_cycles(conn, params["rid"])


def prepare(conn: Connection, round_id: UUID, owner: str, job=None) -> Summary:
    params = {"rid": round_id, "owner": owner}
    row = conn.execute(READ_PLAN, params).mappings().one_or_none()
    if row is None:
        raise HTTPException(403, "Only this round’s organizer can plan exchanges")
    if row["phase"] == "cancelled":
        raise HTTPException(409, "This round was cancelled")
    frozen = row["frozen_plan"]
    version = row["snapshot_version"]
    if job and (row["phase"] != "open" or version != job["version"]):
        raise HTTPException(409, "Preview no longer current")
    if row["phase"] == "open":
        if not row["ready"]:
            raise HTTPException(409, "Freeze after the request cutoff and before offers expire")
        rows, support = inputs(conn, params)
        try:
            with planner_span():
                plans = match_round(round_id, rows, support, row["objective"])
            frozen = serialize_plan(rows, plans)
            frozen["objective"] = row["objective"]
        except ValueError as error:
            raise HTTPException(422, str(error)) from error
        # READ COMMITTED: take the lock only after the CPU work. Membership,
        # conflicts and market approvals can change without a version bump.
        latest = conn.execute(LOCK, params).mappings().one_or_none()
        if not latest or latest["phase"] != "open" or latest["snapshot_version"] != version:
            raise HTTPException(409, "Round changed. Reload the plan.")
        if job and not conn.scalar(text("""
            SELECT 1 FROM preview_jobs WHERE round_id=:round_id AND version=:version
              AND generation=:generation AND attempts=:attempts AND state='queued' FOR UPDATE
        """), dict(job)):
            raise HTTPException(409, "Scheduled preview changed")
        if latest["objective"] != row["objective"] or inputs(conn, params) != (rows, support):
            raise HTTPException(409, "Matching inputs changed. Reload the plan.")
        version = conn.execute(FREEZE, dict(params, plan=json.dumps(frozen))).scalar_one_or_none()
        if version is None:
            raise HTTPException(409, "Freeze after the request cutoff and before offers expire")
    return Summary(
        version=version, published=row["phase"] == "published",
        # Older snapshots recorded only the baseline count.
        greedy_slot_cycles=frozen.get("greedy_slot_cycles"),
        upper_bound=frozen.get("upper_bound", sum(map(len, frozen["cycles"]))),
        stop=frozen.get("stop", "proved"),
        greedy_count=frozen["greedy_count"],
        slot_cycles=[[m["original"] for m in cycle] for cycle in frozen["cycles"]],
    )


@router.post("/{round_id}/publish", status_code=204)
def publish(round_id: UUID, body: Version, owner: User) -> None:
    params = {"rid": round_id, "owner": owner}
    with database().begin() as conn:
        row = conn.execute(LOCK, params).mappings().one_or_none()
        if row is None:
            raise HTTPException(403, "Only this round’s organizer can publish")
        if row["phase"] == "cancelled":
            raise HTTPException(409, "This round was cancelled")
        if body.version != row["snapshot_version"] or row["phase"] == "open":
            raise HTTPException(409, "Load the current frozen plan before publishing")
        if row["phase"] == "published":
            return
        if row.get("requires_faculty") and not conn.scalar(text("""
            SELECT 1 FROM faculty_reviews f JOIN section_delegates d ON d.id = f.grant_id
            WHERE f.round_id = :rid AND f.version = :version AND d.role = 'faculty'
            FOR SHARE OF d, f
        """), {"rid": round_id, "version": body.version}):
            raise HTTPException(409, "Faculty approval is required for this version")
        if conn.execute(PUBLISH, dict(params, version=body.version)).scalar_one_or_none() is None:
            raise HTTPException(409, "Publication window closed")


@router.post("/{round_id}/approve", status_code=204)
def approve(round_id: UUID, body: Version, owner: User) -> None:
    params = {"rid": round_id, "owner": owner, "version": body.version}
    with database().begin() as conn:
        grant = conn.scalar(text("""
            SELECT d.id FROM rounds r JOIN section_delegates d ON d.section_id = r.section_id
            WHERE r.id = :rid AND d.subject = :owner AND d.role = 'faculty' AND r.organizer <> :owner
              AND NOT EXISTS (SELECT FROM assignments WHERE round_id = r.id AND owner = :owner)
            FOR UPDATE OF r FOR SHARE OF d
        """), params)
        if not grant:
            raise HTTPException(403, "Only independent faculty assigned to this section may approve")
        if not conn.scalar(text("""
            INSERT INTO faculty_reviews (round_id, version, grant_id)
            SELECT id, snapshot_version, :grant FROM rounds
            WHERE id = :rid AND phase = 'frozen' AND requires_faculty AND snapshot_version = :version
              AND clock_timestamp() < proposal_expiry
            ON CONFLICT DO NOTHING RETURNING round_id
        """), {**params, "grant": grant}):
            raise HTTPException(409, "Refresh the frozen plan before approving")
