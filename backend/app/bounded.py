"""Budgeted cycle packing for live rounds and offline experiments."""

import random
from collections import defaultdict
from dataclasses import dataclass
from time import monotonic
from typing import Literal

from .cycles import Cycle, individual_cycles, team_cycles
from .planner import EXACT_LIMIT, LIVE_LIMIT, Objective, Plan, Plans, _greedy, compare_plans, cycle_costs
from .rounds import Participant, validate_round


@dataclass(frozen=True)
class Result:
    plan: Plan
    upper_bound: int
    components: int
    candidates: int
    nodes: int
    stop: Literal["proved", "timeout", "node_limit", "candidate_limit"]

    @property
    def people(self) -> int:
        return sum(map(len, self.plan))


def components(cycles: list[Cycle]) -> list[list[Cycle]]:
    # Only feasible cycles that share a person can compete for a seat.
    incident: dict[str, list[int]] = defaultdict(list)
    for i, cycle in enumerate(cycles):
        for owner in cycle:
            incident[owner].append(i)
    groups = []
    seen = set()
    for i in range(len(cycles)):
        if i in seen:
            continue
        pending = [i]
        group = []
        while pending:
            index = pending.pop()
            if index in seen:
                continue
            seen.add(index)
            group.append(cycles[index])
            for owner in cycles[index]:
                pending.extend(incident.pop(owner, []))
        groups.append(sorted(group, key=lambda c: (len(c), c)))
    return groups


def warm_start(group: list[Cycle]) -> Plan:
    return max(_greedy(group), _greedy(sorted(group, key=lambda c: (-len(c), c))),
               key=lambda plan: sum(map(len, plan)))


def direct_fallback(rows: list[Participant], deadline: float) -> Plan:
    """A truncated cycle prefix may only contain the first owner's triples."""
    remaining = {row["slot"]: row for row in rows}
    pairs = []
    for row in sorted(rows, key=lambda r: r["owner"]):
        if monotonic() >= deadline:
            break
        if row["slot"] not in remaining:
            continue
        for slot in sorted(row["accepts"]):
            other = remaining.get(slot)
            if other and row["slot"] in other["accepts"]:
                pairs.append((row["owner"], other["owner"]))
                del remaining[slot], remaining[row["slot"]]
                break
    return tuple(pairs)


def solve(rows: list[Participant], *, node_limit: int = 50_000, seconds: float = 1,
          candidate_limit: int = 50_000) -> Result:
    if min(node_limit, seconds, candidate_limit) < 0:
        raise ValueError("Search budgets must be nonnegative")
    if any(row.get("team") for row in rows):
        raise ValueError("The offline bounded solver only supports individual rosters")
    validate_round(rows)
    deadline = monotonic() + seconds

    def check_time() -> None:
        if monotonic() >= deadline:
            raise TimeoutError

    cycles = []
    try:
        check_time()
        for cycle in individual_cycles(rows, check_time):
            if len(cycles) == candidate_limit:
                plan = warm_start(sorted(cycles, key=lambda c: (len(c), c)))
                pairs = direct_fallback(rows, deadline)
                if 2 * len(pairs) > sum(map(len, plan)):
                    plan = pairs
                return Result(plan, len(rows), 0, len(cycles), 0, "candidate_limit")
            cycles.append(cycle)
    except TimeoutError:
        return Result(_greedy(cycles), len(rows), 0, len(cycles), 0, "timeout")

    return search(cycles, {}, node_limit, deadline)


def improve(group: list[Cycle], plan: Plan, costs: dict[Cycle, int], nodes: int, node_limit: int,
            deadline: float, target: int, perturb: bool = True) -> tuple[Plan, int]:
    """Iterated local search over one group of competing cycles.

    A move forces one unused cycle in, evicts the (at most three) cycles it blocks and refills the
    freed seats. Plain descent keeps a move only if it helps more people, or the same people at
    lower cost. When descent stalls, a seeded random cycle is forced in and descent restarts; the
    result is kept if it is at least as good. The seed is fixed, so equal inputs and budgets give
    equal plans. Every candidate tried counts as one node against the shared budget.
    """
    cost = lambda cycle: costs.get(cycle, 0)
    chosen = set(plan)
    holder: dict[str, Cycle] = {}
    touching: dict[str, list[Cycle]] = defaultdict(list)
    for cycle in group:
        for owner in cycle:
            touching[owner].append(cycle)
    for options in touching.values():
        options.sort(key=lambda c: (-len(c), cost(c), c))
    order = sorted(group, key=lambda c: (cost(c), -len(c), c))

    def rebuild() -> None:
        holder.clear()
        holder.update({owner: cycle for cycle in chosen for owner in cycle})

    def score() -> tuple[int, int]:
        return sum(map(len, chosen)), -sum(map(cost, chosen))

    def exhausted() -> bool:
        return nodes >= node_limit or monotonic() >= deadline

    def insert(candidate: Cycle, force: bool) -> bool:
        nonlocal nodes
        nodes += 1
        evicted = {holder[o] for o in candidate if o in holder}
        if len(evicted) > (3 if force else 2):
            return False
        taken = set(candidate)
        freed = {o for cycle in evicted for o in cycle} - taken
        refill = []
        for owner in sorted(freed):
            if owner in taken:
                continue
            for other in touching[owner]:
                # Only seats that are free now, or were just vacated, may be reused.
                if all(o not in taken and (o not in holder or holder[o] in evicted) for o in other):
                    refill.append(other)
                    taken.update(other)
                    break
        gain = len(candidate) + sum(map(len, refill)) - sum(map(len, evicted))
        saved = sum(map(cost, evicted)) - cost(candidate) - sum(map(cost, refill))
        if not force and (gain, saved) <= (0, 0):
            return False
        chosen.difference_update(evicted)
        for cycle in evicted:
            for owner in cycle:
                del holder[owner]
        for cycle in (candidate, *refill):
            chosen.add(cycle)
            holder.update(dict.fromkeys(cycle, cycle))
        return True

    def descend() -> bool:
        improved = True
        while improved:
            improved = False
            for candidate in order:
                if candidate in chosen:
                    continue
                if exhausted():
                    return False
                improved |= insert(candidate, False)
        return True

    rebuild()
    complete = descend()
    best, best_plan = score(), set(chosen)
    rng = random.Random(len(group))
    stale = 0
    while perturb and complete and best[0] < target and stale < 300 and not exhausted():
        candidate = rng.choice(order)
        if candidate in chosen:
            continue
        insert(candidate, True)
        complete = descend()
        now = score()
        if now > best:
            stale = 0
        else:
            stale += 1
        if now >= best:
            best, best_plan = now, set(chosen)
        else:
            chosen.clear()
            chosen.update(best_plan)
            rebuild()
    if score() < best:
        chosen.clear()
        chosen.update(best_plan)
    return tuple(sorted(chosen)), nodes


def exact(group: list[Cycle], plan: Plan, costs: dict[Cycle, int], nodes: int, cap: int,
          deadline: float, perfect: tuple[int, int]) -> tuple[Plan, int, bool]:
    """Depth-first search for the best packing of one group. Returns (plan, nodes, proved)."""
    def score(chosen):
        return sum(map(len, chosen)), -sum(costs.get(c, 0) for c in chosen)

    best = score(plan)
    owners = sorted({name for cycle in group for name in cycle})
    bit = {name: 1 << i for i, name in enumerate(owners)}
    options = defaultdict(list)
    for cycle in sorted(group, key=lambda c: costs.get(c, 0)):
        options[bit[cycle[0]]].append((sum(bit[name] for name in cycle), cycle))
    # For identical remaining seats, only the best prefix can improve the result.
    reached = {}
    stack = [((1 << len(owners)) - 1, 0, 0, ())]
    while stack and best != perfect:
        if monotonic() >= deadline or nodes >= cap:
            return plan, nodes, False
        remaining, count, quality, chosen = stack.pop()
        nodes += 1
        if (count, quality) > best:
            plan, best = chosen, (count, quality)
        if (count + remaining.bit_count(), quality) <= best or reached.get(remaining, (-1, 0)) >= (count, quality):
            continue
        reached[remaining] = count, quality
        first = remaining & -remaining
        stack.append((remaining ^ first, count, quality, chosen))
        for mask, cycle in reversed(options[first]):
            if remaining & mask == mask:
                stack.append((remaining ^ mask, count + len(cycle), quality - costs.get(cycle, 0), chosen + (cycle,)))
    return plan, nodes, True


def search(cycles: list[Cycle], costs: dict[Cycle, int], node_limit: int, deadline: float) -> Result:
    """Warm start, cheap descent, exact search per group, then perturbation where proof failed.

    Small groups are settled first so that one large group cannot starve them, and each group's
    exact search may use only a share of what is left. The upper bound stays the group size
    unless the group was proved.
    """
    def score(plan):
        return sum(map(len, plan)), -sum(costs.get(c, 0) for c in plan)

    groups = components(cycles)
    plans = [max(warm_start(group), _greedy(sorted(group, key=lambda c: costs.get(c, 0))),
                 key=score) for group in groups]
    bounds = [len({name for cycle in group for name in cycle}) for group in groups]
    pending = [i for i in sorted(range(len(groups)), key=lambda i: (bounds[i], i))
               if score(plans[i]) != (bounds[i], 0)]
    nodes = 0
    for i in pending:
        plans[i], nodes = improve(groups[i], plans[i], costs, nodes, node_limit, deadline, bounds[i], False)
    unproved = []
    for position, i in enumerate(pending):
        if score(plans[i]) == (bounds[i], 0):
            continue
        cap = nodes + max(0, node_limit - nodes) // (2 * (len(pending) - position))
        plans[i], nodes, proved = exact(groups[i], plans[i], costs, nodes, cap, deadline, (bounds[i], 0))
        if proved:
            bounds[i] = score(plans[i])[0]
        else:
            unproved.append(i)
    for position, i in enumerate(unproved):
        cap = nodes + max(0, node_limit - nodes) // (len(unproved) - position)
        plans[i], nodes = improve(groups[i], plans[i], costs, nodes, cap, deadline, bounds[i])
    # Reaching the group size is itself a proof, whichever search got there.
    unproved = [i for i in unproved if score(plans[i]) != (bounds[i], 0)]
    stop = "proved"
    if unproved:
        stop = "timeout" if monotonic() >= deadline else "node_limit"
    selected = tuple(sorted(cycle for plan in plans for cycle in plan))
    return Result(selected, sum(bounds), len(groups), len(cycles), nodes, stop)


def live_plans(rows: list[Participant], supported: set[Cycle], objective: Objective = "satisfaction", *, node_limit=50_000, seconds=1,
               triple_limit=50_000) -> Plans:
    if len(rows) > LIVE_LIMIT:
        raise ValueError(f"Rounds support at most {LIVE_LIMIT} participants")
    ranks = {row["owner"]: row.get("ranks") or {} for row in rows}
    if len(rows) <= EXACT_LIMIT:
        return compare_plans(rows, ranks, supported, objective)
    validate_round(rows)
    deadline = monotonic() + seconds
    teams = any(row.get("team") for row in rows)
    generate = team_cycles if teams else individual_cycles
    # Enumerate every mutual pair first, even when the triple graph is dense.
    pairs = set(generate([dict(row, pair_only=True) for row in rows]))
    candidates = pairs.copy()
    truncated = False
    for cycle in generate(rows):
        if cycle in pairs:
            continue
        if len(candidates) - len(pairs) >= triple_limit or monotonic() >= deadline:
            truncated = True
            break
        candidates.add(cycle)
    if truncated and not teams:
        # Approved triples outside the prefix still compete, subject to current choices.
        by_id = {r["owner"]: r for r in rows}
        for cycle in supported:
            if len(cycle) == 3 and len(set(cycle)) == 3 and set(cycle) <= by_id.keys() and all(
                not by_id[a].get("pair_only") and by_id[b]["slot"] in by_id[a]["accepts"]
                for a, b in zip(cycle, cycle[1:] + cycle[:1])
            ):
                candidates.add(cycle)
    ordered = sorted(candidates, key=lambda c: (len(c), c))
    result = search(ordered, cycle_costs(rows, ordered, ranks, supported, objective), node_limit, deadline)
    eligible = frozenset(person for cycle in ordered for person in cycle)
    return Plans(_greedy(ordered), result.plan, len(rows) if truncated else result.upper_bound,
                 "candidate_limit" if truncated else result.stop, eligible)
