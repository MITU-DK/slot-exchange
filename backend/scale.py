"""Run isolated synthetic planner measurements on Linux with python -m backend.scale."""

import argparse
import json
import platform
import resource
import subprocess
import sys
from math import ceil
from statistics import median
from time import perf_counter

from .app.bounded import solve
from .benchmark import workload

SIZES = (100, 500, 1000, 5000)
SHAPES = ("sparse", "skewed", "sections", "dense")
MAX_EDGES = 800_000
MEMORY_MIB = 192
CASE_TIMEOUT = 15
CANDIDATES = 30_000
NODES = 20_000
SECONDS = 1.0


def build(shape: str, size: int, seed: int):
    if shape != "sections":
        return workload(shape, size, seed)
    rows = []
    # Independent sections of 10, each with three choices per student.
    for index in range(size // 10):
        prefix = f"{index}/"
        for row in workload("sparse", 10, seed + index):
            rows.append({"owner": prefix + row["owner"], "slot": prefix + row["slot"],
                         "accepts": [prefix + slot for slot in row["accepts"]]})
    return rows


def measure(shape: str, size: int, seed: int, repeats: int) -> dict:
    rows = build(shape, size, seed)
    elapsed = []
    runs = []
    for _ in range(repeats):
        start = perf_counter()
        result = solve(rows, node_limit=NODES, seconds=SECONDS, candidate_limit=CANDIDATES)
        elapsed.append((perf_counter() - start) * 1000)
        runs.append({"people": result.people, "upper_bound": result.upper_bound,
                     "stop": result.stop, "nodes": result.nodes, "candidates": result.candidates})
    return {"median_ms": round(median(elapsed), 2), "max_ms": round(max(elapsed), 2),
            "peak_rss_kib": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss, "runs": runs}


def isolated(shape: str, size: int, seed: int, repeats: int) -> dict:
    edges = size * (ceil(.75 * (size - 1)) if shape == "dense" else 3)
    item = {"shape": shape, "size": size, "edges": edges}
    if edges > MAX_EDGES:
        return item | {"skipped": "edge_budget"}
    try:
        run = subprocess.run([sys.executable, "-B", "-m", "backend.scale", "--worker", shape, str(size),
                              "--seed", str(seed), "--repeats", str(repeats)],
                             timeout=CASE_TIMEOUT, capture_output=True, text=True, check=True)
    except subprocess.TimeoutExpired:
        return item | {"stopped": "process_timeout"}
    return item | json.loads(run.stdout)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--worker", nargs=2, help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.repeats < 1:
        parser.error("positive repeat count required")
    if args.worker:
        shape, n = args.worker
        if shape not in SHAPES or int(n) not in SIZES:
            parser.error("unknown measurement")
        limit = MEMORY_MIB * 1024 * 1024
        resource.setrlimit(resource.RLIMIT_AS, (limit, limit))
        try:
            print(json.dumps(measure(shape, int(n), args.seed, args.repeats)))
        except MemoryError:
            print(json.dumps({"stopped": "memory_limit"}))
        return
    print(json.dumps({
        "python": platform.python_version(), "machine": platform.machine(),
        "seed": args.seed, "repeats": args.repeats, "memory_mib": MEMORY_MIB,
        "max_edges": MAX_EDGES, "node_limit": NODES, "candidate_limit": CANDIDATES,
        "search_seconds": SECONDS, "process_timeout_seconds": CASE_TIMEOUT,
        "cases": [isolated(shape, size, args.seed, args.repeats) for size in SIZES for shape in SHAPES],
    }, indent=2))


if __name__ == "__main__":
    main()
