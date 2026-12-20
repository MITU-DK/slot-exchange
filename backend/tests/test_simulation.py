from backend.app.simulation import simulate


def test_anonymous_scenarios_show_the_cost_of_direct_swaps(participants):
    result = simulate(participants)
    assert result.direct_people == 2
    for scenario in result.scenarios:
        assert scenario.people == 6
        assert scenario.patterns[0].model_dump() == {"groups": 3, "size": 1, "copies": 2}
    assert result.no_cycle is None and result.overlap is None
    assert "S1" not in result.model_dump_json()


def test_small_cohort_hides_ranks_and_unmatched_categories(participants):
    participants[0]["accepts"] = []
    result = simulate(participants)
    assert all(scenario.people < 5 and scenario.mean_rank is None and scenario.worst_rank is None
               for scenario in result.scenarios)
    assert result.no_cycle is None and result.overlap is None


def test_group_sizes_are_preserved():
    rows = [{"owner": p, "slot": p, "team": team, "accepts": list(other)}
            for members, team, other in [("AB", "red", "CD"), ("CD", "blue", "AB")] for p in members]
    result = simulate(rows)
    assert result.teams and result.direct_people == 4
    assert result.scenarios[0].patterns[0].model_dump() == {"groups": 2, "size": 2, "copies": 1}
    assert "red" not in result.model_dump_json()


def test_large_unmatched_groups_explain_the_two_causes():
    rows = [{"owner": str(i), "slot": str(i), "accepts": []} for i in range(12)]
    for i in range(1, 7):
        rows[0]["accepts"].append(str(i))
        rows[i]["accepts"].append("0")
    result = simulate(rows)
    assert result.no_cycle == 5 and result.overlap == 5
