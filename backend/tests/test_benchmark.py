from collections import Counter

import pytest

from backend.app.rounds import validate_round
from backend.benchmark import measure, workload


@pytest.mark.parametrize("shape", ["sparse", "dense", "skewed"])
def test_seeded_inputs_are_reproducible(shape):
    rows = workload(shape, 18, 42)
    validate_round(rows)
    assert rows == workload(shape, 18, 42)
    assert rows != workload(shape, 18, 43)
    assert all(len(row["accepts"]) == (13 if shape == "dense" else 3) for row in rows)


def test_skew_concentrates_demand_without_increasing_choices():
    def demand(shape):
        return Counter(s for r in workload(shape, 18, 42) for s in r["accepts"])
    assert max(demand("skewed").values()) == 17
    assert max(demand("sparse").values()) < 17


def test_report_separates_memory_and_latency(participants):
    report = measure(participants, 3, True)
    assert report["optimal_people"] == 6 and report["greedy_people"] == 2
    assert len(report["input_sha256"]) == 64
    for run in report["timings"].values():
        assert run["peak_python_bytes"] > 0
        assert run["p95_ms"] >= run["median_ms"] >= 0
