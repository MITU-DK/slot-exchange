from collections.abc import Callable, Iterator

from .rounds import Participant, validate_round

Cycle = tuple[str, ...]


def find_cycles(rows: list[Participant]) -> set[Cycle]:
    """Each participant wants the next person's slot, including last to first."""
    validate_round(rows)
    if any(row.get("team") for row in rows):
        return set(team_cycles(rows))
    return set(individual_cycles(rows))


def individual_cycles(rows: list[Participant], check_budget: Callable[[], None] | None = None) -> Iterator[Cycle]:
    """Stream a validated individual roster in deterministic order."""
    owner_of = {row["slot"]: row["owner"] for row in rows}
    wants = {
        row["owner"]: {owner_of[slot] for slot in row["accepts"]}
        for row in rows
    }

    direct = {row["owner"] for row in rows if row.get("pair_only")}
    ordered = {name: sorted(targets) for name, targets in wants.items()}
    for first in sorted(wants):
        for second in ordered[first]:
            if check_budget:
                check_budget()
            # Start only at the smallest ID to skip rotations without reversing edges.
            if second <= first:
                continue
            if first in wants[second]:
                yield first, second
            if first in direct or second in direct:
                continue
            for third in ordered[second]:
                if third not in direct and third > first and first in wants[third]:
                    yield first, second, third


def team_cycles(rows: list[Participant]) -> Iterator[Cycle]:
    groups: dict[str, list[Participant]] = {}
    for row in sorted(rows, key=lambda person: person["owner"]):
        team = row.get("team")
        if not team:
            raise ValueError("All participants must have a team")
        groups.setdefault(team, []).append(row)

    # The lowest owner ID represents the group for canonical cycle ordering.
    representatives = {members[0]["owner"]: members for members in groups.values()}
    graph: list[Participant] = []
    for name, members in representatives.items():
        common = set.intersection(*(set(row["accepts"]) for row in members))
        graph.append({
            "owner": name, "slot": name,
            "accepts": [other for other, donors in representatives.items()
                        if name != other and len(donors) == len(members)
                        and all(donor["slot"] in common for donor in donors)],
            "pair_only": any(row.get("pair_only") for row in members),
        })
    # Interleave teams so the next owner in the cycle donates a compatible
    # seat. One cycle means one proposal and a single unanimous vote.
    return (
        tuple(person["owner"] for index in zip(*(representatives[name] for name in cycle))
              for person in index)
        for cycle in individual_cycles(graph)
    )
