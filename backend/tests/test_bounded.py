import pytest
from backend.app.bounded import solve
from backend.app.cycles import find_cycles
from backend.app.planner import compare_plans
from backend.benchmark import workload


@pytest.mark.parametrize("shape", ["sparse", "dense", "skewed"])
def test_bounded_coverage_agrees_with_exact_and_preserves_disjointness(shape):
    for seed in range(40):
        rows = workload(shape, 10, seed)
        optimum = sum(map(len, compare_plans(rows).exact))
        for limit in [0, 5, 10000]:
            result = solve(rows, node_limit=limit)
            assert result.people <= optimum <= result.upper_bound
            assert len({p for c in result.plan for p in c}) == result.people
            assert set(result.plan) <= find_cycles(rows)
            assert result.nodes <= limit
            if limit == 10000:
                assert result.stop == "proved"
                assert result.people == optimum == result.upper_bound
                assert result == solve(rows[::-1], node_limit=limit)


def test_limits_preserve_valid_bounds(participants):
    timed = solve(participants, seconds=0)
    assert timed.stop == "timeout" and timed.upper_bound == 6
    capped = solve(participants, candidate_limit=1)
    assert capped.stop == "candidate_limit" and capped.people == 2 and capped.upper_bound == 6
    limited = solve(workload("skewed", 18, 42), node_limit=0)
    assert limited.stop == "node_limit" and limited.people < limited.upper_bound


def test_independent_groups_exceed_reference_size():
    rows = [{"owner": str(i), "slot": str(i), "accepts": [str(i ^ 1)]} for i in range(100)]
    rows[0]["accepts"].append("2")  # a one-way edge cannot connect feasible cycles
    result = solve(rows)
    assert result.components == 50
    assert result.nodes == 0 and result.people == result.upper_bound == 100


def test_truncated_dense_prefix_still_checks_mutual_pairs_across_the_roster():
    rows = workload("all_choices", 100, 42)
    result = solve(rows, candidate_limit=100)
    assert result.stop == "candidate_limit" and result.candidates == 100
    assert result.people == 100
    assert len({p for c in result.plan for p in c}) == 100
    assert solve(rows[::-1], candidate_limit=100) == result


def test_live_parity_and_search_objective():
    from backend.app.bounded import live_plans, search
    from backend.app.planner import cycle_costs
    from backend.app.incremental import IncrementalPlanner

    for n in range(2, 19):
        for seed in range(5):
            rows = workload("sparse", n, seed)
            for row in rows:
                row["ranks"] = {slot: i + 1 for i, slot in enumerate(row["accepts"])}
            ranks = {r["owner"]: r["ranks"] for r in rows}
            cycles = sorted(find_cycles(rows))
            market = set(cycles[::2])
            expected = compare_plans(rows, ranks, market)
            assert live_plans(rows, market) == expected
            assert IncrementalPlanner().update(rows, market) == expected
            costs = cycle_costs(rows, cycles, ranks, market)
            result = search(cycles, costs, 50000, float("inf"))
            assert result.stop == "proved"
            assert result.people == sum(map(len, expected.exact))
            assert sum(costs[c] for c in result.plan) == sum(costs[c] for c in expected.exact)


def test_live_large_teams_market_and_search_limits():
    from backend.app.bounded import live_plans

    teams = [{"owner": str(i), "slot": str(i), "team": str(i // 2),
              "accepts": [str((i // 2 ^ 1) * 2 + j) for j in range(2)]} for i in range(200)]
    result = live_plans(teams, set())
    assert result.upper_bound == 200 and len(result.exact) == 50
    assert set(result.exact) == find_cycles(teams)
    rows = [{"owner": str(i), "slot": str(i), "accepts": []} for i in range(200)]
    rows[0].update(accepts=["1", "2"], ranks={"1": 1, "2": 2})
    rows[1]["accepts"] = rows[2]["accepts"] = ["0"]
    support = {("0", "2")}
    assert live_plans(rows, support).exact == (("0", "1"),)
    rows[0]["ranks"] = {}
    assert live_plans(rows, support).exact == (("0", "2"),)
    limited = live_plans(rows, support, node_limit=0)
    assert limited.stop == "node_limit" and limited.upper_bound == 3
    dense = live_plans(workload("all_choices", 200, 42), set(), triple_limit=10)
    assert dense.stop == "candidate_limit" and dense.upper_bound == 200
    assert len(set(p for c in dense.selected for p in c)) == 200


def _random_roster(n, choices, seed):
    import random
    rng = random.Random(seed)
    return [{"owner": f"P{i:03}", "slot": f"S{i:03}",
             "accepts": [f"S{j:03}" for j in rng.sample([x for x in range(n) if x != i], choices)]}
            for i in range(n)]


# Optimum people helped, computed once offline for the same rosters with scipy.optimize.milp
# (set packing over every cycle, solver status "optimal"). scipy is not a project dependency.
@pytest.mark.parametrize(("choices", "seed", "optimum", "share"), [(8, 0, 154, .95), (8, 1, 159, .95), (12, 0, 199, .90)])
def test_live_plan_for_200_students_stays_close_to_the_true_optimum(choices, seed, optimum, share):
    from backend.app.bounded import live_plans
    rows = _random_roster(200, choices, seed)
    result = live_plans(rows, set())
    people = [p for cycle in result.selected for p in cycle]
    assert len(people) == len(set(people)), "a student appears in two exchanges"
    assert set(result.selected) <= find_cycles(rows)
    assert optimum >= len(people) >= share * optimum
    assert result.upper_bound >= optimum
    assert sum(map(len, result.greedy)) < len(people)
