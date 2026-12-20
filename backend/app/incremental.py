"""Reuse exact plans only for unchanged, independent parts of one round."""

import json
from hashlib import sha256
from functools import lru_cache
from threading import Lock
from uuid import UUID

from .bounded import live_plans
from .planner import EXACT_LIMIT, Objective, Plans, compare_plans
from .rounds import Participant, validate_round


class IncrementalPlanner:
    """Keep only the latest snapshot. The caller owns the per-round lifetime."""

    def __init__(self) -> None:
        self._large: tuple[bytes, Plans] | None = None
        self._previous: dict[tuple, Plans] = {}
        self.recomputed: list[tuple[str, ...]] = []

    def update(self, rows: list[Participant], supported: set[tuple[str, ...]] | None = None,
               objective: Objective = "satisfaction") -> Plans:
        if len(rows) > EXACT_LIMIT:
            # Retain one digest rather than a copy of up to 39,800 ranked edges.
            key = sha256(json.dumps([objective, rows, sorted(supported or ())], sort_keys=True).encode()).digest()
            if not self._large or self._large[0] != key:
                self._large = key, live_plans(rows, supported or set(), objective)
            return self._large[1]
        validate_round(rows)
        people = {row["owner"]: row for row in rows}
        owners = {row["slot"]: row["owner"] for row in rows}
        neighbors = {name: set() for name in people}
        leaders = {}
        for name, row in people.items():
            if row.get("team"):
                first = leaders.setdefault(row["team"], name)
                neighbors[name].add(first)
                neighbors[first].add(name)
            for slot in row["accepts"]:
                peer = owners[slot]
                neighbors[name].add(peer)
                neighbors[peer].add(name)

        remaining = set(people)
        updated = {}
        self.recomputed = []
        while remaining:
            component = set()
            stack = [min(remaining)]
            while stack:
                name = stack.pop()
                if name in component:
                    continue
                component.add(name)
                stack.extend(neighbors[name] - component)
            remaining -= component
            names = tuple(sorted(component))
            group = [people[name] for name in names]
            ranks = {name: people[name].get("ranks") or {} for name in names}
            interest = frozenset(cycle for cycle in supported or () if component.issuperset(cycle))
            key = (tuple((name, people[name]["slot"], people[name].get("team"), tuple(sorted(people[name]["accepts"])),
                          tuple(sorted(ranks[name].items())), people[name].get("pair_only", False)) for name in names), interest, objective)
            if key in self._previous:
                updated[key] = self._previous[key]
            else:
                self.recomputed.append(names)
                updated[key] = compare_plans(group, ranks, set(interest), objective)
        self._previous = updated
        greedy = [cycle for plan in updated.values() for cycle in plan.greedy]
        exact = [cycle for plan in updated.values() for cycle in plan.exact]
        return Plans(tuple(sorted(greedy, key=lambda c: (len(c), c))), tuple(sorted(exact)))


@lru_cache(maxsize=128)
def _round_state(round_id: UUID):
    return Lock(), IncrementalPlanner()


def match_round(round_id: UUID, rows: list[Participant], supported: set[tuple[str, ...]],
                objective: Objective = "satisfaction") -> Plans:
    # Only computation is serialized. Each reader supplies its own complete database snapshot.
    lock, planner = _round_state(round_id)
    with lock:
        return planner.update(rows, supported, objective)
