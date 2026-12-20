from backend.app.planner import compare_plans
from backend.app.rounds import validate_round
from backend.scale import build, isolated, measure


def test_dense_5000_is_rejected_before_materializing():
    assert isolated("dense", 5000, 42, 1)["skipped"] == "edge_budget"


def test_section_measurement_matches_independent_reference():
    rows = build("sections", 100, 42)
    validate_round(rows)
    expected = sum(sum(map(len, compare_plans(rows[i:i + 10]).exact)) for i in range(0, 100, 10))
    result = measure("sections", 100, 42, 2)
    assert len(result["runs"]) == 2
    for run in result["runs"]:
        assert run["people"] == run["upper_bound"] == expected
        assert run["stop"] == "proved"
