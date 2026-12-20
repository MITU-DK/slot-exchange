"""Reproduce planner timings with python -m backend.benchmark from the project root."""

import argparse
import gc
import json
import platform
import tracemalloc
from hashlib import sha256
from math import ceil
from pathlib import Path
from random import Random
from statistics import median
from time import perf_counter_ns

from .app.bounded import solve as bounded_search
from .app.cycles import find_cycles
from .app.planner import Plans, _exact, _greedy, compare_plans
from .app.rounds import Participant


def workload(shape: str, n: int, seed: int) -> list[Participant]:
    """Use the same choice count for sparse and skewed to isolate concentration."""
    if n < 2:
        raise ValueError("A workload needs at least two people")
    if shape not in {"sparse", "dense", "skewed", "all_choices", "one_unreachable"}:
        raise ValueError(f"Unknown workload: {shape}")
    rng = Random(seed + n)
    slots = [f"S{i:02d}" for i in range(n)]
    popular = rng.sample(range(n), min(2, max(1, n // 10))) if shape == "skewed" else []
    rows: list[Participant] = []
    for i, slot in enumerate(slots):
        if shape in {"sparse", "dense", "skewed"}:
            degree = ceil(.75 * (n - 1)) if shape == "dense" else min(3, n - 1)
            targets = {j for j in popular if j != i}
            while len(targets) < degree:
                j = rng.randrange(n)
                if j != i and j not in targets:
                    targets.add(j)
            options = [slots[j] for j in sorted(targets)]
        else:
            options = [s for s in slots if s != slot and (shape == "all_choices" or s != slots[-1])]
        rows.append({"owner": f"P{i:02d}", "slot": slot, "accepts": options})
    return rows


def cases(seed: int):
    sample = Path(__file__).resolve().parents[1] / "examples" / "round.json"
    yield "sample", json.loads(sample.read_text())["participants"]
    for n in (6, 12, 18):
        for shape in ("sparse", "dense", "skewed", "all_choices", "one_unreachable"):
            yield shape, workload(shape, n, seed)


def peak_bytes(solve, rows: list[Participant]) -> int:
    # Trace a separate invocation so the allocation profiler cannot bias latency.
    gc.collect()
    tracemalloc.start()
    try:
        solve(rows)
        return tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()


def unpruned(rows: list[Participant]) -> Plans:
    """Original solver path for the same valid, size-bounded benchmark inputs."""
    cycles = sorted(find_cycles(rows), key=lambda cycle: (len(cycle), cycle))
    owners = sorted(row["owner"] for row in rows)
    return Plans(_greedy(cycles), _exact(owners, cycles, {}))


def measure(rows: list[Participant], repeats: int, compare: bool) -> dict:
    solvers = [("current", compare_plans)]
    if compare:
        solvers.append(("unpruned", unpruned))
    expected = compare_plans(rows)
    elapsed = {name: [] for name, _ in solvers}
    # Warm up each path once, then alternate order to reduce timing bias.
    for trial in range(-1, repeats):
        for name, solve in solvers:
            start = perf_counter_ns()
            plans = solve(rows)
            duration = (perf_counter_ns() - start) / 1_000_000
            if plans != expected:
                raise RuntimeError(f"{name} returned different exchange groups")
            if trial >= 0:
                elapsed[name].append(duration)
        solvers.reverse()
    return {
        "input_sha256": sha256(json.dumps(rows, sort_keys=True).encode()).hexdigest(),
        "choices": sum(len(row["accepts"]) for row in rows),
        "people": len(rows), "cycles": len(find_cycles(rows)),
        "greedy_people": sum(map(len, expected.greedy)),
        "optimal_people": sum(map(len, expected.exact)),
        "timings": {
            name: {
                "peak_python_bytes": peak_bytes(solve, rows),
                "median_ms": round(median(elapsed[name]), 4),
                "p95_ms": round(sorted(elapsed[name])[ceil(.95 * repeats) - 1], 4),
            } for name, solve in solvers
        },
    }


def comparison(rows: list[Participant], nodes: int, seconds: float) -> dict:
    reference = compare_plans(rows)
    optimum = sum(map(len, reference.exact))
    triples = _greedy(sorted(find_cycles(rows), key=lambda c: (-len(c), c)))
    result = bounded_search(rows, node_limit=nodes, seconds=seconds)
    if not result.people <= optimum <= result.upper_bound:
        raise RuntimeError("Search bounds disagree with the exact reference")
    return {
        "longest_first_people": sum(map(len, triples)),
        "bounded_people": result.people, "upper_bound": result.upper_bound,
        "gap_to_reference_people": optimum - result.people,
        "unproved_people": result.upper_bound - result.people,
        "nodes": result.nodes, "components": result.components, "stop": result.stop,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repeats", type=int, default=30)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--compare", action="store_true", help="Also time the unpruned solver")
    parser.add_argument("--bounded", action="store_true", help="Compare coverage against the exact solver")
    parser.add_argument("--nodes", type=int, default=50000)
    parser.add_argument("--seconds", type=float, default=1)
    args = parser.parse_args()
    if args.nodes < 0 or args.seconds < 0:
        parser.error("search budgets must be nonnegative")
    if args.repeats < 1:
        parser.error("repeats must be positive")
    results = []
    for name, rows in cases(args.seed):
        item = {"case": name, **measure(rows, args.repeats, args.compare)}
        if args.bounded:
            item["search"] = comparison(rows, args.nodes, args.seconds)
        results.append(item)
    print(json.dumps({
        "python": platform.python_version(), "machine": platform.machine(),
        "seed": args.seed, "repeats": args.repeats,
        "search_budget": {"nodes": args.nodes, "seconds": args.seconds} if args.bounded else None,
        "results": results,
    }, indent=2))


if __name__ == "__main__":
    main()
