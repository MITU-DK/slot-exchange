from random import Random

from backend.app.cycles import find_cycles
from backend.app.objectives import compare_objectives
from backend.app.planner import compare_plans
from backend.benchmark import workload


def test_fairness_can_trade_total_satisfaction_for_better_worst_choice():
    # AB and CD give ranks 1,1,1,3. AC and BD give 2,2,2,1.
    # X opts out. D’s second choice stays ranked.
    choices = {"A": "BC", "B": "AD", "C": "DA", "D": "BXC", "X": ""}
    rows = [{"owner": name, "slot": name, "accepts": list(options),
             "ranks": {target: i + 1 for i, target in enumerate(options)}}
            for name, options in choices.items()]
    coverage, total, fair = compare_objectives(rows)
    assert coverage.plan == total.plan == (("A", "B"), ("C", "D"))
    assert total.ranks == (3, 1, 1, 1)
    assert fair.plan == (("A", "C"), ("B", "D"))
    assert fair.ranks == (2, 2, 2, 1)
    assert compare_objectives(rows[::-1]) == [coverage, total, fair]


def test_equal_choices_keep_the_reference_tie_break(participants):
    expected = compare_plans(participants).exact
    for result in compare_objectives(participants):
        assert result.plan == expected
        assert result.ranks == (1,) * 6


def test_rank_objectives_against_independent_enumeration():
    for seed in range(40):
        rows = workload("sparse", 6, seed)
        rng = Random(seed)
        for row in rows:
            rng.shuffle(row["accepts"])
            row["ranks"] = {slot: rank for rank, slot in enumerate(row["accepts"], 1)}
        ranks = {r["owner"]: r["ranks"] for r in rows}
        slots = {r["owner"]: r["slot"] for r in rows}
        feasible = [(set(), ())]
        for c in find_cycles(rows):
            values = tuple(ranks[name][slots[donor]] for name, donor in zip(c, c[1:] + c[:1]))
            feasible += [(used.union(c), vals + values) for used, vals in feasible if used.isdisjoint(c)]
        all_ranks = [tuple(sorted(vals, reverse=True)) for _, vals in feasible]
        coverage, total, fair = compare_objectives(rows)
        assert coverage.people == total.people == fair.people == max(map(len, all_ranks))
        assert total.plan == compare_plans(rows, ranks).exact
        assert sum(total.ranks) == min(sum(v) for v in all_ranks if len(v) == coverage.people)
        assert fair.ranks == min(v for v in all_ranks if len(v) == coverage.people)


def test_live_policy_changes_invalidate_cache_at_both_sizes():
    from backend.app.incremental import IncrementalPlanner

    for size in (5, 200):
        choices = {"A": "BC", "B": "AD", "C": "DA", "D": "BXC", "X": ""}
        choices.update({str(i): "" for i in range(size - 5)})
        rows = [{"owner": name, "slot": name, "accepts": list(options),
                 "ranks": {target: i + 1 for i, target in enumerate(options)}} for name, options in choices.items()]
        planner = IncrementalPlanner()
        assert planner.update(rows).selected == (("A", "B"), ("C", "D"))
        assert planner.update(rows, {("A", "B")}, "fairness").selected == (("A", "C"), ("B", "D"))
        assert planner.update(rows, {("A", "C")}, "participation").selected == (("A", "C"), ("B", "D"))
