from dataclasses import dataclass
from typing import Literal

from .cycles import Cycle, find_cycles
from .rounds import Participant

Objective = Literal["participation", "satisfaction", "fairness"]
LIVE_LIMIT = 200
EXACT_LIMIT = 18
Plan = tuple[Cycle, ...]


@dataclass(frozen=True)
class Plans:
    greedy: Plan
    selected: Plan
    upper_bound: int | None = None
    stop: str = "proved"
    eligible: frozenset[str] | None = None

    @property
    def exact(self) -> Plan:
        """Compatibility for exact-only comparisons and benchmarks."""
        if self.stop != "proved":
            raise ValueError("The search did not prove optimality")
        return self.selected


def compare_plans(rows: list[Participant], ranks: dict[str, dict[str, int]] | None = None,
                  supported: set[tuple[str, ...]] | None = None,
                  objective: Objective = "satisfaction") -> Plans:
    if len(rows) > EXACT_LIMIT:
        raise ValueError(f"Exact comparison supports at most {EXACT_LIMIT} participants")
    cycles = sorted(find_cycles(rows), key=lambda cycle: (len(cycle), cycle))
    # Only owners in a feasible cycle can contribute to the DP upper bound.
    # Keeping their ID order preserves the tie-break when others are skipped.
    owners = sorted({owner for cycle in cycles for owner in cycle})
    penalties = cycle_costs(rows, cycles, ranks, supported, objective)
    return Plans(_greedy(cycles), _exact(owners, cycles, penalties))


def cycle_costs(rows, cycles, ranks, supported, objective: Objective = "satisfaction") -> dict[Cycle, int]:
    penalties = {}
    if objective not in ("participation", "satisfaction", "fairness"):
        raise ValueError("Unknown matching objective")
    if ranks and objective != "participation":
        # Base n+1 keeps a worse rank more expensive than every better rank together.
        # A conflict can filter choices without renumbering their original priorities.
        def cost(rank):
            if not 1 <= rank <= LIVE_LIMIT:
                raise ValueError("Rank outside the supported range")
            return (len(rows) + 1) ** (rank - 1) - 1 if objective == "fairness" else rank - 1

        slots = {row["owner"]: row["slot"] for row in rows}
        for cycle in cycles:
            penalties[cycle] = sum(
                cost(ranks.get(owner, {}).get(slots[donor], 1))
                for owner, donor in zip(cycle, cycle[1:] + cycle[:1])
            )
    if supported:
        # A one-rank improvement outweighs every possible market tie-break.
        penalties = {cycle: penalties.get(cycle, 0) * (len(rows) + 1) +
                     (0 if cycle in supported else len(cycle)) for cycle in cycles}
    return penalties


def _greedy(cycles: list[Cycle]) -> Plan:
    used: set[str] = set()
    selected: list[Cycle] = []
    for cycle in cycles:
        if used.isdisjoint(cycle):
            selected.append(cycle)
            used.update(cycle)
    return tuple(selected)


def _exact(owners: list[str], cycles: list[Cycle], penalties: dict[Cycle, int]) -> Plan:
    bit = {owner: 1 << i for i, owner in enumerate(owners)}
    options: dict[int, list[tuple[int, Cycle]]] = {b: [] for b in bit.values()}
    for cycle in cycles:
        # The smallest remaining member must be first in a canonical cycle.
        mask = sum(bit[owner] for owner in cycle)
        options[bit[cycle[0]]].append((mask, cycle))

    scores = {0: (0, 0)}
    choices: dict[int, tuple[int, Cycle | None]] = {}

    def best(remaining: int) -> tuple[int, int]:
        if remaining in scores:
            return scores[remaining]

        first = remaining & -remaining
        score = (-1, 0)
        perfect = (remaining.bit_count(), 0)
        # Equal scores keep the first cycle in length/ID order, ahead of skipping.
        for mask, cycle in options[first]:
            if remaining & mask != mask:
                continue
            count, quality = best(remaining ^ mask)
            candidate = (len(cycle) + count, quality - penalties.get(cycle, 0))
            if candidate > score:
                score = candidate
                choices[remaining] = (remaining ^ mask, cycle)
                if score == perfect:
                    break

        if score[0] < remaining.bit_count():
            skip = best(remaining ^ first)
            if skip > score:
                score = skip
                choices[remaining] = (remaining ^ first, None)
        scores[remaining] = score
        return score

    remaining = (1 << len(owners)) - 1
    best(remaining)
    plan: list[Cycle] = []
    while remaining:
        remaining, chosen = choices[remaining]
        if chosen is not None:
            plan.append(chosen)
    return tuple(plan)
