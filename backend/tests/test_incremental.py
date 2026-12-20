from random import Random

from backend.app.incremental import IncrementalPlanner
from backend.app.planner import compare_plans


def test_reuse_split_merge_and_market_interest():
    planner = IncrementalPlanner()
    rows = [{"owner": i, "slot": i, "accepts": [j]} for i, j in zip("ABCD", "BADC")]
    assert planner.update(rows) == compare_plans(rows)
    planner.update(rows[::-1])
    assert planner.recomputed == []
    planner.update(rows, {("A", "B")})
    assert planner.recomputed == [("A", "B")]
    rows[0]["accepts"].append("D")
    assert planner.update(rows) == compare_plans(rows)
    assert planner.recomputed == [tuple("ABCD")]
    rows[0]["accepts"].clear()
    assert planner.update(rows) == compare_plans(rows)
    assert planner.recomputed == [("A", "B"), ("C", "D")]


def test_ranked_edits_match_full_recomputation():
    rng = Random(712)
    planner = IncrementalPlanner()
    rows = [{"owner": i, "slot": i, "accepts": []} for i in "ABCDEFGH"]
    for _ in range(250):
        row = rng.choice(rows)
        selected = [peer["slot"] for peer in rows if peer != row and rng.random() < 0.25]
        row["accepts"] = selected
        row["ranks"] = {slot: i for i, slot in enumerate(selected, 1)}
        ranks = {item["owner"]: item.get("ranks", {}) for item in rows}
        assert planner.update(rows) == compare_plans(rows, ranks)


def test_concurrent_snapshots_never_borrow_another_requests_plan():
    from concurrent.futures import ThreadPoolExecutor
    from uuid import uuid4

    from backend.app.incremental import match_round

    ids = [uuid4(), uuid4()]
    rows = [{"owner": i, "slot": i, "accepts": [j]} for i, j in zip("ABCD", "BADC")]

    def run(i):
        request = [*rows]
        if i % 3:
            request[0] = {**request[0], "accepts": []}
        assert match_round(ids[i % 2], request, set()) == compare_plans(request)

    with ThreadPoolExecutor(max_workers=3) as pool:
        list(pool.map(run, range(100)))


def test_direct_only_change_invalidates_triple_but_preserves_pairs():
    planner = IncrementalPlanner()
    rows = [{"owner": i, "slot": i, "accepts": [j]} for i, j in zip("ABC", "BCA")]
    rows[1]["accepts"].append("A")
    assert planner.update(rows).exact == (("A", "B", "C"),)
    for row in rows:
        row["pair_only"] = True
        assert planner.update(rows).exact == (("A", "B"),)
        row["pair_only"] = False
        assert planner.update(rows).exact == (("A", "B", "C"),)


def test_teams_are_indivisible_even_when_one_member_opts_out():
    planner = IncrementalPlanner()
    rows = [{"owner": i, "slot": i, "team": name, "accepts": list(wants)}
            for i, name, wants in [("A", "red", "CD"), ("B", "red", "CD"),
                                    ("C", "blue", "AB"), ("D", "blue", "AB")]]
    assert planner.update(rows).exact == (("A", "C", "B", "D"),)
    rows[1]["accepts"] = []
    assert planner.update(rows).exact == ()
    rows[1]["accepts"] = ["C", "D"]
    rows.append({"owner": "E", "slot": "E", "team": "blue", "accepts": ["A", "B"]})
    rows[0]["accepts"].append("E")
    rows[1]["accepts"].append("E")
    assert planner.update(rows).exact == ()


def test_three_team_rotation_needs_every_members_permission():
    rows = [{"owner": actor, "slot": actor, "team": team, "accepts": list(targets)}
            for team, members, targets in [("red", "AB", "CD"), ("green", "CD", "EF"), ("blue", "EF", "AB")]
            for actor in members]
    assert compare_plans(rows).exact == (("A", "C", "E", "B", "D", "F"),)
    rows[-1]["pair_only"] = True
    assert compare_plans(rows).exact == ()


def test_large_snapshot_invalidates_on_market_rank_and_choice_edits():
    planner = IncrementalPlanner()
    rows = [{"owner": str(i), "slot": str(i), "accepts": []} for i in range(200)]
    rows[0]["accepts"] = ["1", "2"]
    rows[1]["accepts"] = ["0"]
    rows[2]["accepts"] = ["0"]
    first = planner.update(rows)
    assert planner.update(rows) is first
    assert first.selected == (("0", "1"),)
    market = {("0", "2")}
    assert planner.update(rows, market).selected == (("0", "2"),)
    rows[0]["ranks"] = {"1": 1, "2": 2}
    assert planner.update(rows, market).selected == (("0", "1"),)
    rows[1]["accepts"].clear()
    assert planner.update(rows, market).selected == (("0", "2"),)
