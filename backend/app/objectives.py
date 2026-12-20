"""Compare counterfactual plans without changing the publication policy."""

from dataclasses import dataclass

from .cycles import find_cycles
from .planner import EXACT_LIMIT, Objective, Plan, _exact, cycle_costs
from .rounds import Participant

OBJECTIVES: tuple[Objective, ...] = ("participation", "satisfaction", "fairness")


@dataclass(frozen=True)
class Outcome:
    objective: Objective
    plan: Plan
    ranks: tuple[int, ...]

    @property
    def people(self) -> int:
        return len(self.ranks)


def compare_objectives(rows: list[Participant]) -> list[Outcome]:
    if len(rows) > EXACT_LIMIT:
        raise ValueError(f"Exact comparison supports at most {EXACT_LIMIT} participants")
    cycles = sorted(find_cycles(rows), key=lambda c: (len(c), c))
    owners = sorted({name for cycle in cycles for name in cycle})
    slots = {row["owner"]: row["slot"] for row in rows}
    preferences = {row["owner"]: row.get("ranks") or {} for row in rows}
    ranks = {
        cycle: tuple(preferences[owner].get(slots[donor], 1)
                     for owner, donor in zip(cycle, cycle[1:] + cycle[:1]))
        for cycle in cycles
    }
    if any(not 1 <= rank <= EXACT_LIMIT for values in ranks.values() for rank in values):
        raise ValueError("Rank outside the supported range")

    outcomes = []
    for objective in OBJECTIVES:
        costs = cycle_costs(rows, cycles, preferences, None, objective)
        plan = _exact(owners, cycles, costs)
        outcomes.append(Outcome(objective, plan, tuple(sorted(
            (rank for cycle in plan for rank in ranks[cycle]), reverse=True
        ))))
    return outcomes
