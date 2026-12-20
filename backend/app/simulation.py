"""Read one organizer-authorized snapshot, then compare it outside the transaction."""

from collections import Counter
from uuid import UUID

from fastapi import APIRouter, HTTPException, Response
from pydantic import BaseModel
from sqlalchemy import text

from .cycles import find_cycles
from .objectives import Objective, compare_objectives
from .planner import EXACT_LIMIT, compare_plans
from .preferences import User, database
from .publication import ROSTER
from .rounds import Participant

router = APIRouter(prefix="/rounds")


class Pattern(BaseModel):
    groups: int
    size: int
    copies: int


class Scenario(BaseModel):
    objective: Objective
    people: int
    patterns: list[Pattern]
    mean_rank: float | None
    worst_rank: int | None


class Simulation(BaseModel):
    total: int
    teams: bool
    direct_people: int
    scenarios: list[Scenario]
    no_cycle: int | None
    overlap: int | None


def simulate(rows: list[Participant]) -> Simulation:
    outcomes = compare_objectives(rows)
    teams = {row["owner"]: row.get("team") for row in rows}
    grouped = any(teams.values())
    eligible = {owner for cycle in find_cycles(rows) for owner in cycle}
    direct = compare_plans([dict(row, pair_only=True) for row in rows])
    scenarios = []
    for outcome in outcomes:
        patterns = Counter()
        for cycle in outcome.plan:
            groups = len({teams[name] for name in cycle}) if grouped else len(cycle)
            patterns[groups, len(cycle) // groups] += 1
        scenarios.append(Scenario(
            objective=outcome.objective, people=outcome.people,
            patterns=[Pattern(groups=g, size=s, copies=n) for (g, s), n in sorted(patterns.items())],
            mean_rank=round(sum(outcome.ranks) / outcome.people, 2) if outcome.people >= 5 else None,
            worst_rank=max(outcome.ranks) if outcome.people >= 5 else None,
        ))
    # Suppress both categories together to prevent recovering a small count by subtraction.
    no_cycle = len(rows) - len(eligible)
    overlap = len(eligible) - outcomes[0].people
    disclose = min(no_cycle, overlap) >= 5
    return Simulation(total=len(rows), teams=grouped, direct_people=sum(map(len, direct.exact)),
                      scenarios=scenarios, no_cycle=no_cycle if disclose else None,
                      overlap=overlap if disclose else None)


@router.get("/{round_id}/simulation")
def simulation(round_id: UUID, owner: User, response: Response) -> Simulation:
    response.headers["Cache-Control"] = "no-store"
    with database().connect() as conn:
        conn.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"))
        allowed = conn.scalar(text("""
            SELECT phase IN ('open', 'frozen') AND request_cutoff <= statement_timestamp()
                AND statement_timestamp() < proposal_expiry
            FROM rounds r WHERE r.id=:rid AND round_staff(r, :owner)='owner'
        """), {"rid": round_id, "owner": owner})
        if allowed is None:
            raise HTTPException(403, "Only this round’s organizer can compare scenarios")
        if not allowed:
            raise HTTPException(409, "Compare scenarios after requests close and before publication")
        rows = [dict(row) for row in conn.execute(ROSTER, {"rid": round_id}).mappings()]
    if len(rows) > EXACT_LIMIT:
        raise HTTPException(422, "Exact scenario comparisons support up to 18 participants")
    return simulate(rows)
