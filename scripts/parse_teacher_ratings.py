#!/usr/bin/env python3
"""Parse school teacher rating files into usable CSVs for inter-rater analysis.

Sources:
  1. "CAS Ratings — PACER Research.xlsx"  — Google Form with 65 school teachers,
     each rated all 150 pairs on three CAS dimensions.
  2. "CAS_Rating_Sheet_150.xlsx"           — Rating sheet used by expert raters;
     H1 (STEM Teacher) column is fully filled (150 rows).

Outputs (written to data/labels/):
  teachers_aggregate.csv     — per-pair mean ± SD across all 65 teachers
  teachers_individual.csv    — long-format: one row per (teacher_idx, pair_id)
  H4_ratings.csv             — H1 column from CAS_Rating_Sheet_150.xlsx (STEM Teacher)
"""
from __future__ import annotations

import csv
import statistics
import sys
from pathlib import Path

try:
    import openpyxl
except ImportError:
    print("openpyxl not installed. Run: pip install openpyxl", file=sys.stderr)
    sys.exit(1)

ROOT = Path(__file__).parents[1]
FORM_XLSX   = ROOT / "CAS Ratings — PACER Research.xlsx"
SHEET_XLSX  = ROOT / "CAS_Rating_Sheet_150.xlsx"
OUT_DIR     = ROOT / "data" / "labels"


# ── 1. Parse Google Form teacher data ────────────────────────────────────────

def parse_form_ratings() -> tuple[list[dict], list[dict]]:
    """Return (individual_rows, aggregate_rows) from Google Form xlsx."""
    wb = openpyxl.load_workbook(str(FORM_XLSX), read_only=True, data_only=True)
    ws = wb["Form Responses 1"]
    rows = list(ws.iter_rows(values_only=True))
    header = rows[0]

    # Build column-index lookup for each pair's three dimensions
    # Columns are: "[N] Grade Match", "[N] Prereq Coverage", "[N] Bloom Alignment"
    pair_cols: dict[int, dict[str, int]] = {}
    for idx, col in enumerate(header):
        if col and "[" in str(col):
            # Extract pair number and dimension name
            bracket_end = str(col).index("]")
            pair_n = int(str(col)[1:bracket_end])
            dim = str(col)[bracket_end + 2:].strip()
            if pair_n not in pair_cols:
                pair_cols[pair_n] = {}
            if "Grade Match" in dim:
                pair_cols[pair_n]["grade_match"] = idx
            elif "Prereq" in dim:
                pair_cols[pair_n]["prereq_coverage"] = idx
            elif "Bloom" in dim:
                pair_cols[pair_n]["bloom_fit"] = idx

    teacher_rows = rows[1:]  # skip header
    n_teachers = len(teacher_rows)
    print(f"Teachers found: {n_teachers}")
    print(f"Pairs found: {len(pair_cols)}")

    individual: list[dict] = []
    aggregate:  list[dict] = []

    for pair_n in sorted(pair_cols.keys()):
        pair_id = pair_n  # 1-indexed, matches H1/H2/H3 CSVs
        cols = pair_cols[pair_n]

        gm_vals, pc_vals, bf_vals = [], [], []
        for t_idx, t_row in enumerate(teacher_rows, start=1):
            gm = t_row[cols["grade_match"]]
            pc = t_row[cols["prereq_coverage"]]
            bf = t_row[cols["bloom_fit"]]

            if gm is None or pc is None or bf is None:
                continue  # skip incomplete row

            gm_v, pc_v, bf_v = int(gm), int(pc), int(bf)
            individual.append({
                "pair_id":         pair_id,
                "teacher_idx":     t_idx,
                "grade_match":     gm_v,
                "prereq_coverage": pc_v,
                "bloom_fit":       bf_v,
            })
            gm_vals.append(gm_v)
            pc_vals.append(pc_v)
            bf_vals.append(bf_v)

        n = len(gm_vals)
        if n == 0:
            continue

        def _mean(v): return round(statistics.mean(v), 3)
        def _sd(v):   return round(statistics.stdev(v), 3) if len(v) > 1 else 0.0

        aggregate.append({
            "pair_id":        pair_id,
            "n_raters":       n,
            "gm_mean":        _mean(gm_vals),
            "gm_sd":          _sd(gm_vals),
            "pc_mean":        _mean(pc_vals),
            "pc_sd":          _sd(pc_vals),
            "bf_mean":        _mean(bf_vals),
            "bf_sd":          _sd(bf_vals),
        })

    return individual, aggregate


# ── 2. Parse H4 (STEM Teacher) from CAS_Rating_Sheet_150.xlsx ───────────────

def parse_rating_sheet_h1() -> list[dict]:
    """Extract H1 (STEM Teacher) column from CAS_Rating_Sheet_150.xlsx."""
    wb = openpyxl.load_workbook(str(SHEET_XLSX), read_only=True, data_only=True)
    ws = wb["RATING SHEET"]
    rows = list(ws.iter_rows(values_only=True))

    # Row 0 is merged header; row 1 is column labels; data starts row 2
    # pair_0000 → pair_id 1 (1-indexed)
    result: list[dict] = []
    for row in rows[2:]:
        if not (row[0] and str(row[0]).startswith("pair_")):
            continue
        pair_n = int(str(row[0]).replace("pair_", "")) + 1  # pair_0000 → 1
        gm, pc, bf = row[5], row[6], row[7]
        if gm is None:
            continue
        result.append({
            "pair_id":         pair_n,
            "grade_match":     int(gm),
            "prereq_coverage": int(pc),
            "bloom_fit":       int(bf),
        })

    return result


# ── Main ──────────────────────────────────────────────────────────────────────

def _write_csv(path: Path, rows: list[dict], fieldnames: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fieldnames)
        w.writeheader()
        w.writerows(rows)
    print(f"Wrote {len(rows)} rows → {path}")


def main() -> None:
    # 1. Google Form teacher data
    print("Parsing Google Form teacher ratings…")
    individual, aggregate = parse_form_ratings()
    _write_csv(
        OUT_DIR / "teachers_individual.csv",
        individual,
        ["pair_id", "teacher_idx", "grade_match", "prereq_coverage", "bloom_fit"],
    )
    _write_csv(
        OUT_DIR / "teachers_aggregate.csv",
        aggregate,
        ["pair_id", "n_raters", "gm_mean", "gm_sd", "pc_mean", "pc_sd", "bf_mean", "bf_sd"],
    )

    # 2. H4 from rating sheet
    print("\nParsing H1 (STEM Teacher) from CAS_Rating_Sheet_150.xlsx as H4…")
    h4 = parse_rating_sheet_h1()
    _write_csv(
        OUT_DIR / "H4_ratings.csv",
        h4,
        ["pair_id", "grade_match", "prereq_coverage", "bloom_fit"],
    )

    # 3. Summary statistics
    print("\n── Summary ──────────────────────────────────────────")
    if aggregate:
        gm_means = [r["gm_mean"] for r in aggregate]
        pc_means = [r["pc_mean"] for r in aggregate]
        bf_means = [r["bf_mean"] for r in aggregate]
        overall_gm = round(statistics.mean(gm_means), 3)
        overall_pc = round(statistics.mean(pc_means), 3)
        overall_bf = round(statistics.mean(bf_means), 3)
        print(f"Teacher pool ({aggregate[0]['n_raters']} raters × {len(aggregate)} pairs):")
        print(f"  Grade Match mean:      {overall_gm}")
        print(f"  Prereq Coverage mean:  {overall_pc}")
        print(f"  Bloom Fit mean:        {overall_bf}")

    if h4:
        h4_gm = statistics.mean(r["grade_match"] for r in h4)
        h4_pc = statistics.mean(r["prereq_coverage"] for r in h4)
        h4_bf = statistics.mean(r["bloom_fit"] for r in h4)
        print(f"\nH4 (STEM Teacher, {len(h4)} pairs):")
        print(f"  Grade Match mean:      {round(h4_gm, 3)}")
        print(f"  Prereq Coverage mean:  {round(h4_pc, 3)}")
        print(f"  Bloom Fit mean:        {round(h4_bf, 3)}")

    print("\nDone.")


if __name__ == "__main__":
    main()
