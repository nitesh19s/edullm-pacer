#!/usr/bin/env python3
"""Create a stratified 100-query evaluation set from the PACER benchmark.

Stratification:
  Primary:   subject × grade  (3 × 3 = 9 cells, ~11 per cell)
  Secondary: Bloom level within each cell
             — take up to 2 non-"understand" queries first (apply, remember,
               analyze, evaluate, create), then fill with "understand"
             — ensures rare Bloom levels are represented

Output columns match compare_models.py input:
  question_id, language, grade, subject, bloom_level, question, reference_answer

Usage:
    python scripts/sample_benchmark.py \\
        --input  data/processed/benchmark.jsonl \\
        --output data/benchmark/eval_100.csv \\
        --seed   42
"""
from __future__ import annotations

import argparse
import csv
import json
import random
from collections import defaultdict
from pathlib import Path

RARE_BLOOM = ["evaluate", "create", "analyze", "apply", "remember"]
COMMON_BLOOM = "understand"


def load_queries(path: Path) -> list[dict]:
    queries = []
    with path.open(encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                queries.append(json.loads(line))
    return queries


def sample_cell(queries: list[dict], n: int, rng: random.Random) -> list[dict]:
    """Pick n queries from one subject×grade cell with Bloom diversity."""
    by_bloom: dict[str, list[dict]] = defaultdict(list)
    for q in queries:
        by_bloom[q.get("bloom_level", "understand")].append(q)

    selected: list[dict] = []

    # Up to 2 rare-Bloom queries per cell, taken in priority order.
    rare_budget = min(2, n)
    for bloom in RARE_BLOOM:
        if len(selected) >= rare_budget:
            break
        pool = by_bloom.get(bloom, [])
        if pool:
            selected.append(rng.choice(pool))

    # Fill remaining slots with "understand" queries not already chosen.
    chosen_ids = {q["query_id"] for q in selected}
    understand_pool = [q for q in by_bloom.get(COMMON_BLOOM, [])
                       if q["query_id"] not in chosen_ids]
    rng.shuffle(understand_pool)
    remaining = n - len(selected)
    selected.extend(understand_pool[:remaining])

    # Fallback: if cell has fewer than n, take everything.
    if len(selected) < n:
        all_pool = [q for q in queries if q["query_id"] not in {s["query_id"] for s in selected}]
        rng.shuffle(all_pool)
        selected.extend(all_pool[:n - len(selected)])

    return selected


def main() -> None:
    parser = argparse.ArgumentParser(description="Create stratified eval-100 set")
    parser.add_argument("--input",  default="data/processed/benchmark.jsonl")
    parser.add_argument("--output", default="data/benchmark/eval_100.csv")
    parser.add_argument("--total",  type=int, default=100)
    parser.add_argument("--seed",   type=int, default=42)
    args = parser.parse_args()

    rng = random.Random(args.seed)
    queries = load_queries(Path(args.input))

    # Group by subject × grade.
    cells: dict[tuple[str, str], list[dict]] = defaultdict(list)
    for q in queries:
        key = (q.get("subject", "unknown"), q.get("grade", "unknown"))
        cells[key].append(q)

    cell_keys = sorted(cells.keys())
    n_cells = len(cell_keys)
    base = args.total // n_cells          # 11
    extras = args.total % n_cells         # 1

    # Assign targets: first `extras` cells (sorted) get base+1, rest get base.
    targets = {k: base + (1 if i < extras else 0) for i, k in enumerate(cell_keys)}

    selected: list[dict] = []
    print(f"\nStratified sampling (seed={args.seed}, total={args.total}):\n")
    print(f"  {'Subject':<18} {'Grade':<18} {'Pool':>5} {'Target':>7} {'Bloom diversity'}")
    print(f"  {'-'*18} {'-'*18} {'-'*5} {'-'*7} {'-'*30}")
    for key in cell_keys:
        pool = cells[key]
        n = targets[key]
        picked = sample_cell(pool, n, rng)
        bloom_counts = {}
        for q in picked:
            b = q.get("bloom_level", "?")
            bloom_counts[b] = bloom_counts.get(b, 0) + 1
        bloom_str = " | ".join(f"{b}:{c}" for b, c in sorted(bloom_counts.items()))
        print(f"  {key[0]:<18} {key[1]:<18} {len(pool):>5} {len(picked):>7}   {bloom_str}")
        selected.extend(picked)

    print(f"\n  Total selected: {len(selected)}\n")

    # Write CSV.
    out_path = Path(args.output)
    out_path.parent.mkdir(parents=True, exist_ok=True)

    with out_path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=[
            "question_id", "language", "grade", "subject",
            "bloom_level", "question", "reference_answer",
        ])
        writer.writeheader()
        for q in selected:
            # Strip ANSI escape codes from reference answer if present.
            ref = q.get("expected_answer", "")
            import re
            ref = re.sub(r"\x1b\[[0-9;]*[A-Za-z]", "", ref)
            writer.writerow({
                "question_id":      q["query_id"],
                "language":         q.get("extra", {}).get("language", "en"),
                "grade":            q.get("grade", ""),
                "subject":          q.get("subject", ""),
                "bloom_level":      q.get("bloom_level", ""),
                "question":         q.get("text", ""),
                "reference_answer": ref,
            })

    print(f"Wrote {len(selected)} queries to {out_path}")


if __name__ == "__main__":
    main()
