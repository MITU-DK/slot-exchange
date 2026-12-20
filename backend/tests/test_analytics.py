import pytest

from backend.app.analytics import Proportion, breakdown


def test_outcome_counts_keep_the_same_denominator():
    assert breakdown({"confirmed": 12, "declined": 5, "expired": 0}) == {
        "confirmed": Proportion(12, 17), "declined": Proportion(5, 17), "expired": Proportion(0, 17)
    }


def test_small_cells_and_their_complements_are_hidden():
    assert breakdown({}) is None
    assert breakdown({"confirmed": 4, "expired": 0}) is None
    assert breakdown({"confirmed": 48, "expired": 2}) is None
    with pytest.raises(ValueError):
        breakdown({"confirmed": 10, "expired": -1})


def test_replacements_count_as_separate_proposals_and_use_their_own_timing():
    from backend.app.analytics import summarize

    rows = []
    for i in range(5):
        for name in "ABC":
            offers = []
            if name in "AB":
                offers.append(dict(id=f"old{i}", state="declined", initial=True))
            if name in "AC":
                offers.append(dict(id=f"new{i}", state="confirmed", initial=False,
                                   rank=1 if name == "A" else None, seconds=10 + i))
            rows.append(dict(id=i, owner=f"{name}{i}", requested=True, reason="overlap" if name == "C" else None,
                             offers=offers, demand=[10, 11] if name == "A" else [11], hour=9))
    result = summarize("IV", rows)
    assert result.proposals["confirmed"] == Proportion(5, 10)
    assert result.proposals["declined"] == Proportion(5, 10)
    assert result.unmatched["overlap"] == Proportion(5, 5)
    assert result.satisfaction["unranked"] == Proportion(5, 10)
    assert result.confirmation.seconds == 12 and result.confirmation.proposals == 5
    assert result.demand == {10: Proportion(5, 15), 11: Proportion(15, 15)}
    assert result.capacity == {9: Proportion(15, 15)}
    rows[0]["offers"][0]["state"] = "expired"
    rows[1]["offers"][0]["state"] = "expired"
    assert summarize("IV", rows).proposals is None


def test_repeated_students_do_not_defeat_suppression():
    from backend.app.analytics import hourly, summarize

    assert summarize("IV", [{"owner": "one"}] * 10) is None
    assert hourly([("one", [9])] * 6 + [(str(i), [10]) for i in range(8)]) == {}


def test_demand_and_strategy_suppress_small_cells_and_repeat_requests():
    from backend.app.analytics import compare_coverage, popular_slots, summarize
    rows = [dict(id=1, owner=str(i), title="Labs", wanted=["AM", "AM"] if i < 5 else [],
                 objective="fairness", baseline=True, offers=[{"initial": True}]) for i in range(10)]
    assert popular_slots(rows)[0].requests == Proportion(5, 10)
    assert compare_coverage(rows)[0].selected == Proportion(10, 10)
    rows[0].update(baseline=False, wanted=[])
    assert not popular_slots(rows)
    assert not compare_coverage(rows)
    for row in rows:
        row.update(reason="unproved", offers=[], requested=True, hour=None, demand=[])
    assert summarize("I", rows).unmatched["unknown"] == Proportion(10, 10)
