from itertools import permutations
from random import Random

import pytest

from backend.app.planner import Plan, compare_plans
from backend.app.rounds import Participant


def test_pairs_first_blocks_both_triples(participants: list[Participant]) -> None:
    plans = compare_plans(participants)
    assert plans.greedy == (("A", "B"),)
    assert plans.exact == (("A", "C", "D"), ("B", "E", "F"))


def test_one_triple_beats_one_pair(participants: list[Participant]) -> None:
    participants[1]["accepts"] = ["S1"]
    plans = compare_plans(participants)
    assert plans.greedy == (("A", "B"),)
    assert plans.exact == (("A", "C", "D"),)


def test_skipping_first_owner_can_help_more_people() -> None:
    plans = compare_plans([
        {"owner": "A", "slot": "1", "accepts": ["2"]},
        {"owner": "B", "slot": "2", "accepts": ["1", "3"]},
        {"owner": "C", "slot": "3", "accepts": ["4"]},
        {"owner": "D", "slot": "4", "accepts": ["2"]},
    ])
    assert plans.greedy == (("A", "B"),)
    assert plans.exact == (("B", "C", "D"),)


def test_ties_use_stable_ids_independent_of_input_order() -> None:
    rows: list[Participant] = [
        {"owner": "C", "slot": "3", "accepts": ["1"]},
        {"owner": "A", "slot": "1", "accepts": ["3", "2"]},
        {"owner": "B", "slot": "2", "accepts": ["1"]},
    ]
    plans = compare_plans(rows)
    assert plans.greedy == plans.exact == (("A", "B"),)
    rows[1]["accepts"].reverse()
    assert compare_plans(rows[::-1]) == plans


def test_no_eligible_people_and_roster_limit() -> None:
    rows: list[Participant] = [
        {"owner": str(i), "slot": f"S{i}", "accepts": []} for i in range(19)
    ]
    for roster in ([], rows[:18]):
        plans = compare_plans(roster)
        assert plans.greedy == plans.exact == ()
    rows[0]["accepts"] = ["S17"]
    rows[17]["accepts"] = ["S0"]
    assert compare_plans(rows[:18]).exact == (("0", "17"),)
    with pytest.raises(ValueError, match="18 participants"):
        compare_plans(rows)


def exhaustive_score(rows: list[Participant]) -> int:
    # Enumerate final assignments directly. A fixed point keeps its original slot.
    best = 0
    for assignment in permutations(range(len(rows))):
        moved = [i for i, j in enumerate(assignment) if i != j]
        if len(moved) <= best:
            continue
        for i in moved:
            j = assignment[i]
            if rows[j]["slot"] not in rows[i]["accepts"]:
                break
            if assignment[j] != i and assignment[assignment[j]] != i:
                break
        else:
            best = len(moved)
    return best


def check_plan(rows: list[Participant], plan: Plan) -> int:
    roster = {row["owner"]: row for row in rows}
    used: set[str] = set()
    for cycle in plan:
        assert len(cycle) in (2, 3)
        for i, owner in enumerate(cycle):
            assert owner not in used
            used.add(owner)
            donor = cycle[(i + 1) % len(cycle)]
            assert roster[donor]["slot"] in roster[owner]["accepts"]
    return len(used)


def test_plans_against_exhaustive_assignments() -> None:
    rng = Random(42)
    for _ in range(100):
        rows: list[Participant] = [
            {"owner": str(i), "slot": f"S{i}", "accepts": [
                f"S{j}" for j in range(6) if i != j and rng.random() < 0.4
            ]}
            for i in range(6)
        ]
        plans = compare_plans(rows)
        greedy = check_plan(rows, plans.greedy)
        exact = check_plan(rows, plans.exact)
        assert greedy <= exact == exhaustive_score(rows)


def test_unreachable_owner_preserves_plan_and_tie_order():
    from backend.benchmark import cases

    for shape, rows in cases(42):
        if shape != "one_unreachable":
            continue
        eligible = rows[:-1]
        expected = compare_plans(eligible)
        assert sum(map(len, expected.exact)) == len(eligible)
        assert compare_plans(rows) == expected
        rows[-1]["owner"] = "00-first"
        assert compare_plans(rows[::-1]) == expected


def test_pruning_preserves_groups_and_not_just_coverage():
    from backend.benchmark import unpruned

    rng = Random(1712)
    for n in range(2, 12):
        for _ in range(50):
            unreachable = rng.randrange(n)
            rows = [
                {"owner": str(i), "slot": str(i), "accepts": [
                    str(j) for j in range(n)
                    if j != i and j != unreachable and rng.random() < 0.5
                ]}
                for i in range(n)
            ]
            assert compare_plans(rows) == unpruned(rows)


def test_ranking_breaks_ties_but_cannot_sacrifice_participation():
    rows = [
        {"owner": "A", "slot": "1", "accepts": ["2", "3"]},
        {"owner": "B", "slot": "2", "accepts": ["1"]},
        {"owner": "C", "slot": "3", "accepts": ["1"]},
    ]
    ranks = {"A": {"2": 2, "3": 1}}
    assert compare_plans(rows).exact == (("A", "B"),)
    assert compare_plans(rows, ranks).exact == (("A", "C"),)
    rows[1]["accepts"].append("3")
    assert compare_plans(rows, ranks).exact == (("A", "B", "C"),)


def test_full_coverage_still_compares_ranks():
    rows = [{"owner": i, "slot": i, "accepts": list("ABCD".replace(i, ""))} for i in "ABCD"]
    assert compare_plans(rows, {"A": {"B": 3, "C": 2, "D": 1}}).exact == (("A", "D"), ("B", "C"))


def test_unanimous_market_interest_breaks_only_otherwise_equal_ties():
    rows = [{"owner": i, "slot": i, "accepts": ["B", "C"] if i == "A" else ["A"]} for i in "ABC"]
    interest = {("A", "C")}
    assert compare_plans(rows, supported=interest).exact == (("A", "C"),)
    assert compare_plans(rows, {"A": {"B": 1, "C": 2}}, interest).exact == (("A", "B"),)
