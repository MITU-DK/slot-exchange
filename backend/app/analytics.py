"""Disclosure rules for campus outcome reports."""
from collections import defaultdict
from dataclasses import dataclass
from statistics import mean
from uuid import UUID

from fastapi import APIRouter, Response
from pydantic import BaseModel
from sqlalchemy import Connection, text

from .history import require_admin
from .preferences import User, database

router = APIRouter(prefix="/organizations")

MIN_COHORT = 5


@dataclass(frozen=True)
class Proportion:
    count: int
    total: int


def breakdown(counts: dict[str, int]) -> dict[str, Proportion] | None:
    """Release an exhaustive distribution together or suppress it together.

    Omitting just one rare category lets readers reconstruct its value by
    subtracting the other counts from the published denominator.
    """
    if any(count < 0 for count in counts.values()):
        raise ValueError("Outcome counts cannot be negative")
    total = sum(counts.values())
    if total < MIN_COHORT or any(0 < count < MIN_COHORT for count in counts.values()):
        return None
    return {name: Proportion(count, total) for name, count in counts.items()}


class Timing(BaseModel):
    seconds: float
    proposals: int


class Coverage(BaseModel):
    objective: str
    rounds: int
    selected: Proportion
    baseline: Proportion


class SlotDemand(BaseModel):
    title: str
    slot: str
    requests: Proportion


class Term(BaseModel):
    semester: str | None
    rounds: int
    students: int
    participation: dict[str, Proportion] | None
    proposals: dict[str, Proportion] | None
    unmatched: dict[str, Proportion] | None
    satisfaction: dict[str, Proportion] | None
    confirmation: Timing | None
    demand: dict[int, Proportion]
    capacity: dict[int, Proportion]
    comparison: list[Coverage] = []
    top_slots: list[SlotDemand] = []


# One row per assignment. Only the winning proposal supplies a rank and a
# duration. The offered activity is refreshed when a replacement is issued.
REPORT = text("""
    SELECT r.id, s.semester, r.request_cutoff, a.owner, r.title, r.objective,
           CASE WHEN r.frozen_plan->'greedy_slot_cycles' IS NOT NULL THEN EXISTS (
               SELECT FROM jsonb_array_elements(r.frozen_plan->'greedy_slot_cycles') AS g(members)
               WHERE g.members ? coalesce((SELECT m.original_slot FROM proposal_members m
                    JOIN proposals q ON q.id=m.proposal_id
                    WHERE m.round_id=r.id AND m.owner=a.owner ORDER BY q.cycle_number LIMIT 1), a.slot)
           ) END AS baseline,
           ARRAY(
             SELECT DISTINCT coalesce(t.session_name, t.slot)
             FROM preferences p JOIN slots t USING (round_id, slot)
             WHERE p.round_id=r.id AND p.owner=a.owner
           ) AS wanted,
           r.frozen_plan->'unmatched'->>a.owner AS reason,
           EXISTS (SELECT FROM preferences p WHERE p.round_id=r.id AND p.owner=a.owner) AS requested,
           ARRAY(
               SELECT DISTINCT extract(hour FROM t.starts_at AT TIME ZONE r.time_zone)::int
               FROM preferences p JOIN slots t USING (round_id, slot)
               WHERE p.round_id=r.id AND p.owner=a.owner AND t.starts_at IS NOT NULL
           ) AS demand,
           extract(hour FROM seat.starts_at AT TIME ZONE r.time_zone)::int AS hour,
           ARRAY(
               SELECT json_build_object('id', q.id, 'state', q.state, 'initial', q.replaces IS NULL,
                   'rank', pref.priority, 'seconds', extract(epoch FROM done.occurred_at - sent.occurred_at))
               FROM proposal_members m JOIN proposals q ON q.id=m.proposal_id
               LEFT JOIN preferences pref ON pref.round_id=r.id AND pref.owner=a.owner AND pref.slot=m.offered_slot
               LEFT JOIN round_activity done ON done.round_id=r.id AND done.owner=a.owner AND done.kind='confirmed'
               LEFT JOIN round_activity sent ON sent.round_id=r.id AND sent.owner=a.owner AND sent.kind='offered'
               WHERE m.round_id=r.id AND m.owner=a.owner
           ) AS offers
    FROM rounds r JOIN assignments a ON a.round_id=r.id
    JOIN slots seat ON seat.round_id=r.id AND seat.slot=a.slot
    LEFT JOIN academic_sections s ON s.id=r.section_id
    WHERE r.organization_id=:org AND r.phase='published'
      AND NOT EXISTS (SELECT FROM proposals q WHERE q.round_id=r.id AND q.state='pending')
    ORDER BY r.request_cutoff DESC, r.id
""")


def distribution(groups: dict[str, list[str]]) -> dict[str, Proportion] | None:
    if any(owners and len(set(owners)) < MIN_COHORT for owners in groups.values()):
        return None
    return breakdown({key: len(owners) for key, owners in groups.items()})


def hourly(entries: list[tuple[str, list[int]]]) -> dict[int, Proportion]:
    # Demand is multi-select. Protect both sides of each yes/no question.
    result = {}
    for hour in range(24):
        groups = {"yes": [], "no": []}
        for owner, hours in entries:
            groups["yes" if hour in hours else "no"].append(owner)
        counts = distribution(groups)
        if counts and counts["yes"].count:
            result[hour] = counts["yes"]
    return result


def compare_coverage(rows: list[dict]) -> list[Coverage]:
    buckets = defaultdict(list)
    for row in rows:
        if row.get("baseline") is not None:
            buckets[row["objective"]].append(row)
    result = []
    for objective, group in sorted(buckets.items()):
        # Suppress small differences too. A replacement is not an initial offer.
        cells = defaultdict(set)
        for row in group:
            selected = any(o["initial"] for o in row["offers"])
            cells[(selected, row["baseline"])].add(row["owner"])
        if any(len(owners) < MIN_COHORT for owners in cells.values()):
            continue
        result.append(Coverage(
            objective=objective, rounds=len({row["id"] for row in group}),
            selected=Proportion(sum(any(o["initial"] for o in row["offers"]) for row in group), len(group)),
            baseline=Proportion(sum(row["baseline"] for row in group), len(group)),
        ))
    return result


def popular_slots(rows: list[dict]) -> list[SlotDemand]:
    rosters, requests = defaultdict(set), defaultdict(set)
    for row in rows:
        rosters[row["id"]].add(row["owner"])
        for slot in row.get("wanted", []):
            requests[row["id"], row["title"], slot].add(row["owner"])
    result = []
    for (rid, title, slot), owners in requests.items():
        if min(len(owners), len(rosters[rid] - owners)) >= MIN_COHORT:
            result.append(SlotDemand(title=title, slot=slot, requests=Proportion(len(owners), len(rosters[rid]))))
    return sorted(result, key=lambda item: (-item.requests.count, item.title, item.slot))[:10]


def summarize(semester: str | None, rows: list[dict]) -> Term | None:
    students = len({row["owner"] for row in rows})
    if students < MIN_COHORT:
        return None
    participation = {"requested": [], "no_request": []}
    unmatched = {"filtered": [], "no_cycle": [], "overlap": [], "unknown": []}
    satisfaction = {"first": [], "other": [], "unranked": []}
    outcomes = {state: set() for state in ("confirmed", "declined", "expired", "invalidated")}
    voters = defaultdict(set)
    durations = {}
    demand, capacity = [], []
    for row in rows:
        owner = row["owner"]
        participation["requested" if row["requested"] else "no_request"].append(owner)
        if row["hour"] is not None:
            capacity.append((owner, [row["hour"]]))
        if row["demand"]:
            demand.append((owner, row["demand"]))
        if row["requested"] and not any(o["initial"] for o in row["offers"]):
            unmatched[row["reason"] if row["reason"] in unmatched else "unknown"].append(owner)
        for offer in row["offers"]:
            pid = offer["id"]
            outcomes[offer["state"]].add(pid)
            voters[offer["state"]].add(owner)
            if offer["state"] == "confirmed":
                rank = offer["rank"]
                satisfaction["unranked" if rank is None else "first" if rank == 1 else "other"].append(owner)
                if offer["seconds"] is not None:
                    durations[pid] = max(durations.get(pid, 0), offer["seconds"])
    proposals = breakdown({key: len(ids) for key, ids in outcomes.items()})
    if any(len(people) < MIN_COHORT for people in voters.values()):
        proposals = None
    timing = None
    if proposals and len(durations) >= MIN_COHORT and len(durations) == len(outcomes["confirmed"]):
        timing = Timing(seconds=round(mean(durations.values()), 1), proposals=len(durations))
    return Term(semester=semester, rounds=len({row["id"] for row in rows}), students=students,
                participation=distribution(participation), proposals=proposals, unmatched=distribution(unmatched),
                satisfaction=distribution(satisfaction), confirmation=timing,
                demand=hourly(demand), capacity=hourly(capacity), comparison=compare_coverage(rows))


@router.get("/{org}/analytics")
def analytics(org: UUID, owner: User, response: Response) -> list[Term]:
    response.headers["Cache-Control"] = "no-store"
    with database().begin() as conn:
        require_admin(conn, org, owner)
        return reports(conn, org, include_labels=True)


def reports(conn: Connection, org: UUID, *, include_labels: bool = False) -> list[Term]:
    groups = defaultdict(list)
    for row in conn.execute(REPORT, {"org": org}).mappings():
        groups[row["semester"]].append(dict(row))
    terms = []
    for semester, rows in groups.items():
        term = summarize(semester, rows)
        if term:
            if include_labels:
                term.top_slots = popular_slots(rows)
            terms.append(term)
    return terms
