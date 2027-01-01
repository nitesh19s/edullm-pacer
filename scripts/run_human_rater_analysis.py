"""
Human Rater CAS Validation Analysis
=====================================
Computes:
  1. Cohen's κ between H1 and H2 (per dimension + overall)  [needs both]
  2. Pearson r  between each human rater and each LLM judge  [one rater is enough]
  3. Pearson r  between averaged human ratings and each LLM judge  [needs both]
  4. Suggested α/β/γ weight recalibration based on human κ profile
  5. Updated Table 3 (CAS inter-judge) values for the manuscript

Input options (in priority order):
  A) data/labels/CAS_Rating_Sheet.xlsx   — both H1 and H2 in one file (columns F-H / I-K)
  B) data/labels/H1_ratings.csv          — H1 only (pair_id, grade_match, prereq_coverage, bloom_fit)
     data/labels/H2_ratings.csv          — H2 only (same columns)
  C) Any of the above partially filled — script runs what's available

LLM judge files (always required):
  data/labels/cas_groq_ratings.jsonl     — groq_llama  (Llama-3.3-70B)
  data/labels/cas_groq8b_ratings.jsonl   — groq_llama8b (Llama-3.1-8B)
  data/labels/cas_gemini_ratings.jsonl   — gemini

Output:
  experiments/results_paper/table6_human_rater_validation.json
  experiments/results_paper/table6_human_rater_validation.csv
  Console report with all numbers ready to paste into manuscript

Usage:
  backend/.venv/bin/python scripts/run_human_rater_analysis.py
"""
from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Optional

ROOT = Path(__file__).parents[1]
XLSX_PATH       = ROOT / "data" / "labels" / "CAS_Rating_Sheet.xlsx"
H1_CSV          = ROOT / "data" / "labels" / "H1_ratings.csv"            # Ajay
H2_CSV          = ROOT / "data" / "labels" / "H2_ratings.csv"            # Kritika
H3_CSV          = ROOT / "data" / "labels" / "H3_ratings.csv"            # AI Faculty 4
H4_CSV          = ROOT / "data" / "labels" / "H4_ratings.csv"            # STEM Teacher (CAS_Rating_Sheet_150)
TEACHERS_AGG    = ROOT / "data" / "labels" / "teachers_aggregate.csv"    # 65 school teachers mean
TEACHERS_IND    = ROOT / "data" / "labels" / "teachers_individual.csv"   # 65 × 150 individual ratings
GROQ_JSONL      = ROOT / "data" / "labels" / "cas_groq_ratings.jsonl"
GROQ8B_JSONL    = ROOT / "data" / "labels" / "cas_groq8b_ratings.jsonl"
GEMINI_JSONL    = ROOT / "data" / "labels" / "cas_gemini_ratings.jsonl"
OLLAMA_JSONL    = ROOT / "data" / "labels" / "cas_ollama_ratings.jsonl"
OUT_JSON        = ROOT / "experiments" / "results_paper" / "table6_human_rater_validation.json"
OUT_CSV         = ROOT / "experiments" / "results_paper" / "table6_human_rater_validation.csv"

DIMS = ["grade_match", "prereq_coverage", "bloom_fit"]
DIM_LABELS = {"grade_match": "Grade Match", "prereq_coverage": "Prereq Coverage", "bloom_fit": "Bloom Alignment"}

# ── Utilities ──────────────────────────────────────────────────────────────────

def _kappa(a: list[int], b: list[int], n_cats: int = 5) -> float:
    """Cohen's κ for two raters, integer categories 1..n_cats."""
    assert len(a) == len(b)
    n = len(a)
    # Observed agreement
    po = sum(1 for x, y in zip(a, b) if x == y) / n
    # Expected agreement
    cats = list(range(1, n_cats + 1))
    pe = sum(
        (a.count(c) / n) * (b.count(c) / n)
        for c in cats
    )
    if pe == 1.0:
        return 1.0
    return (po - pe) / (1 - pe)


def _pearson(x: list[float], y: list[float]) -> tuple[float, float]:
    """Returns (r, p-value) using scipy if available, else approximate."""
    try:
        from scipy.stats import pearsonr
        r, p = pearsonr(x, y)
        return float(r), float(p)
    except ImportError:
        n = len(x)
        mx, my = sum(x) / n, sum(y) / n
        num = sum((xi - mx) * (yi - my) for xi, yi in zip(x, y))
        dx  = math.sqrt(sum((xi - mx) ** 2 for xi in x))
        dy  = math.sqrt(sum((yi - my) ** 2 for yi in y))
        if dx == 0 or dy == 0:
            return 0.0, 1.0
        r = num / (dx * dy)
        # Approximate p-value via t-distribution (n-2 df)
        t = r * math.sqrt(n - 2) / math.sqrt(max(1e-9, 1 - r**2))
        # Use normal approx for large n
        p = 2 * (1 - _normal_cdf(abs(t)))
        return r, p


def _normal_cdf(z: float) -> float:
    return 0.5 * (1 + math.erf(z / math.sqrt(2)))


def _load_jsonl(path: Path) -> dict[str, dict]:
    """Returns {pair_id: {grade_match, prereq_coverage, bloom_fit}}"""
    out = {}
    for line in path.read_text().splitlines():
        if not line.strip():
            continue
        d = json.loads(line)
        out[d["pair_id"]] = {
            "grade_match":     d.get("grade_match", None),
            "prereq_coverage": d.get("prereq_coverage", None),
            "bloom_fit":       d.get("bloom_fit", None),
        }
    return out


def _load_xlsx_human(path: Path) -> tuple[dict, dict]:
    """Returns (h1_ratings, h2_ratings) as {pair_id: {grade_match, prereq_coverage, bloom_fit}}"""
    import openpyxl
    wb = openpyxl.load_workbook(path)
    ws = wb["RATING SHEET"]

    h1, h2 = {}, {}
    for row in ws.iter_rows(min_row=3, values_only=True):  # skip 2 header rows
        pair_id = row[0]
        if pair_id is None:
            continue
        h1_g, h1_p, h1_b = row[5], row[6], row[7]
        h2_g, h2_p, h2_b = row[8], row[9], row[10]
        if any(v is not None for v in [h1_g, h1_p, h1_b]):
            h1[pair_id] = {"grade_match": h1_g, "prereq_coverage": h1_p, "bloom_fit": h1_b}
        if any(v is not None for v in [h2_g, h2_p, h2_b]):
            h2[pair_id] = {"grade_match": h2_g, "prereq_coverage": h2_p, "bloom_fit": h2_b}
    return h1, h2


def _load_csv_human(path: Path) -> dict[str, dict]:
    """Loads a CSV with columns: pair_id, grade_match, prereq_coverage, bloom_fit"""
    import csv
    out = {}
    with open(path) as f:
        reader = csv.DictReader(f)
        for row in reader:
            pid = row["pair_id"].strip()
            try:
                gm = int(float(row["grade_match"]))
                pc = int(float(row["prereq_coverage"]))
                bf = int(float(row["bloom_fit"]))
            except (ValueError, TypeError):
                continue
            if not (1 <= gm <= 5 and 1 <= pc <= 5 and 1 <= bf <= 5):
                continue  # skip out-of-range entries (data-entry errors)
            out[pid] = {
                "grade_match":     gm,
                "prereq_coverage": pc,
                "bloom_fit":       bf,
            }
    return out


def _load_teachers_aggregate(path: Path) -> dict[str, dict]:
    """Load teachers_aggregate.csv as a pseudo-rater (mean ratings per pair).
    Returns {pair_id_str: {grade_match, prereq_coverage, bloom_fit}} using float means."""
    import csv
    out = {}
    with open(path) as f:
        for row in csv.DictReader(f):
            pid = row["pair_id"].strip()
            out[pid] = {
                "grade_match":     float(row["gm_mean"]),
                "prereq_coverage": float(row["pc_mean"]),
                "bloom_fit":       float(row["bf_mean"]),
                "_gm_sd":          float(row["gm_sd"]),
                "_pc_sd":          float(row["pc_sd"]),
                "_bf_sd":          float(row["bf_sd"]),
                "_n":              int(row["n_raters"]),
            }
    return out


def _compute_teacher_icc(ind_path: Path) -> dict[str, float]:
    """Compute intraclass correlation (ICC 2,1) across teacher pool per dimension.
    Uses one-way random effects ANOVA approximation."""
    import csv
    from collections import defaultdict

    # Collect all ratings per pair
    pair_ratings: dict[str, dict[str, list[int]]] = defaultdict(lambda: {"grade_match": [], "prereq_coverage": [], "bloom_fit": []})
    with open(ind_path) as f:
        for row in csv.DictReader(f):
            pid = row["pair_id"]
            for dim in ["grade_match", "prereq_coverage", "bloom_fit"]:
                try:
                    val = int(float(row[dim]))
                    if 1 <= val <= 5:
                        pair_ratings[pid][dim].append(val)
                except (ValueError, TypeError):
                    pass

    icc: dict[str, float] = {}
    for dim in ["grade_match", "prereq_coverage", "bloom_fit"]:
        all_vals: list[float] = []
        pair_means: list[float] = []
        for pid, dim_ratings in pair_ratings.items():
            vals = dim_ratings[dim]
            if vals:
                all_vals.extend(vals)
                pair_means.append(sum(vals) / len(vals))

        if len(pair_means) < 2:
            icc[dim] = 0.0
            continue

        grand_mean = sum(all_vals) / len(all_vals)
        n_pairs = len(pair_means)
        k = len(all_vals) / n_pairs  # avg raters per pair

        # Between-subjects SS
        ss_between = sum(k * (m - grand_mean) ** 2 for m in pair_means)
        ms_between = ss_between / (n_pairs - 1)

        # Within-subjects SS
        ss_within = sum(
            (v - pair_means[i]) ** 2
            for i, (pid, dim_ratings) in enumerate(pair_ratings.items())
            for v in dim_ratings[dim]
        )
        df_within = len(all_vals) - n_pairs
        ms_within = ss_within / df_within if df_within > 0 else 0

        icc_val = (ms_between - ms_within) / (ms_between + (k - 1) * ms_within) if ms_between > 0 else 0.0
        icc[dim] = round(icc_val, 3)

    return icc


# ── Main ──────────────────────────────────────────────────────────────────────

def main():
    print("=" * 70)
    print("PACER — Human Rater CAS Validation Analysis")
    print("=" * 70)

    # ── Load LLM judge ratings (optional) ────────────────────────────────
    llm_judges: dict[str, dict] = {}
    for label, path in [
        ("Groq Llama-3.3-70B",  GROQ_JSONL),
        ("Groq Llama-3.1-8B",   GROQ8B_JSONL),
        ("Gemini 2.5 Flash",    GEMINI_JSONL),
        ("gemma4:12b (Ollama)", OLLAMA_JSONL),
    ]:
        if path.exists():
            llm_judges[label] = _load_jsonl(path)
        else:
            print(f"⚠️  LLM judge file not found (skipping): {path.name}")

    if llm_judges:
        all_pairs = sorted(next(iter(llm_judges.values())).keys())
        print(f"\nLLM judges loaded: {len(all_pairs)} pairs each")
    else:
        all_pairs = []
        print("\n⚠️  No LLM judge files found — skipping human-vs-LLM Pearson analysis.")

    # ── Load human ratings ────────────────────────────────────────────────
    h1_ratings: dict = {}
    h2_ratings: dict = {}
    h3_ratings: dict = {}

    # Try xlsx first (both raters in one file)
    if XLSX_PATH.exists():
        h1_xlsx, h2_xlsx = _load_xlsx_human(XLSX_PATH)
        if h1_xlsx:
            h1_ratings = h1_xlsx
            print(f"H1 loaded from xlsx: {len(h1_ratings)} pairs filled")
        if h2_xlsx:
            h2_ratings = h2_xlsx
            print(f"H2 loaded from xlsx: {len(h2_ratings)} pairs filled")

    # Override/supplement with separate CSVs if present
    if H1_CSV.exists():
        h1_ratings = _load_csv_human(H1_CSV)
        print(f"H1 (Ajay) loaded:          {len(h1_ratings)} pairs")
    if H2_CSV.exists():
        h2_ratings = _load_csv_human(H2_CSV)
        print(f"H2 (Kritika) loaded:       {len(h2_ratings)} pairs")
    if H3_CSV.exists():
        h3_ratings = _load_csv_human(H3_CSV)
        print(f"H3 (AI Faculty 4) loaded:  {len(h3_ratings)} pairs")

    h4_ratings: dict = {}
    if H4_CSV.exists():
        h4_ratings = _load_csv_human(H4_CSV)
        print(f"H4 (STEM Teacher) loaded:  {len(h4_ratings)} pairs")

    teacher_agg: dict = {}
    if TEACHERS_AGG.exists():
        teacher_agg = _load_teachers_aggregate(TEACHERS_AGG)
        print(f"Teacher pool (65) loaded:  {len(teacher_agg)} pairs")

    if not h1_ratings and not h2_ratings and not h3_ratings and not h4_ratings:
        print("\n⚠️  No human ratings found.")
        return

    all_human = {
        "H1 (Ajay)":        h1_ratings,
        "H2 (Kritika)":     h2_ratings,
        "H3 (AI Faculty 4)":h3_ratings,
        "H4 (STEM Teacher)":h4_ratings,
    }
    all_human = {k: v for k, v in all_human.items() if v}

    results = {}

    # ── Pairwise Cohen's κ ────────────────────────────────────────────────
    pairs_list = list(all_human.items())
    kappa_all_pairs: dict[str, dict] = {}
    for i in range(len(pairs_list)):
        for j in range(i + 1, len(pairs_list)):
            nameA, ratA = pairs_list[i]
            nameB, ratB = pairs_list[j]
            common = sorted(set(ratA) & set(ratB))
            label = f"{nameA} vs {nameB}"
            print(f"\n── Cohen's κ: {label} ──")
            print(f"   Common pairs: {len(common)}")
            kappa_pair: dict[str, float] = {}
            for dim in DIMS:
                pairs_ok = [p for p in common
                            if ratA[p][dim] is not None and ratB[p][dim] is not None]
                a2 = [int(ratA[p][dim]) for p in pairs_ok]
                b2 = [int(ratB[p][dim]) for p in pairs_ok]
                k = _kappa(a2, b2)
                kappa_pair[dim] = round(k, 3)
                print(f"   {DIM_LABELS[dim]:<22}: κ = {k:.3f}  (n={len(pairs_ok)})")
            kappa_pair["overall_mean"] = round(sum(kappa_pair.values()) / len(kappa_pair), 3)
            print(f"   {'Overall mean':<22}: κ = {kappa_pair['overall_mean']:.3f}")
            kappa_all_pairs[label] = kappa_pair

    results["cohen_kappa_pairwise"] = kappa_all_pairs

    # Backward-compat key (H1 vs H2)
    h1h2_key = "H1 (Ajay) vs H2 (Kritika)"
    results["cohen_kappa_h1_h2"] = kappa_all_pairs.get(h1h2_key, {})
    kappa_h1h2 = results["cohen_kappa_h1_h2"]

    # ── Fleiss κ across all human raters ─────────────────────────────────
    if len(all_human) >= 2:
        print(f"\n── Fleiss κ across {len(all_human)} human raters ──────────────────")
        common_all = sorted(set.intersection(*[set(v.keys()) for v in all_human.values()]))
        print(f"   Common pairs (all raters): {len(common_all)}")
        fleiss_human: dict[str, float] = {}
        try:
            import numpy as np
            for dim in DIMS:
                rater_lists = [[int(v[p][dim]) for p in common_all
                                if v[p][dim] is not None]
                               for v in all_human.values()]
                n_subjects = len(common_all)
                n_raters   = len(all_human)
                mat = np.zeros((n_subjects, 5))
                for p_idx, pid in enumerate(common_all):
                    for v in all_human.values():
                        val = v[pid][dim]
                        if val is not None and 1 <= int(val) <= 5:
                            mat[p_idx, int(val) - 1] += 1
                p_j   = mat.sum(axis=0) / (n_subjects * n_raters)
                p_i   = (mat * (mat - 1)).sum(axis=1) / (n_raters * (n_raters - 1))
                p_bar = p_i.mean()
                p_e   = (p_j ** 2).sum()
                k = float((p_bar - p_e) / (1 - p_e)) if (1 - p_e) > 0 else 0.0
                fleiss_human[dim] = round(k, 3)
                print(f"   {DIM_LABELS[dim]:<22}: Fleiss κ = {k:.3f}  (n={len(common_all)})")
            fleiss_human["overall_mean"] = round(sum(fleiss_human[d] for d in DIMS) / len(DIMS), 3)
            print(f"   {'Overall mean':<22}: Fleiss κ = {fleiss_human['overall_mean']:.3f}")
            results["fleiss_kappa_human"] = fleiss_human
        except ImportError:
            print("   (numpy not available — Fleiss κ skipped)")

        kappa_dims_only = {d: kappa_h1h2[d] for d in DIMS if d in kappa_h1h2}
        overall_kappa_h1h2 = round(sum(kappa_dims_only.values()) / len(kappa_dims_only), 3)
        print(f"  {'Overall mean':<22}: κ = {overall_kappa_h1h2:.3f}")
        results["cohen_kappa_h1_h2"] = {**kappa_h1h2, "overall_mean": overall_kappa_h1h2}
    else:
        print("\n⚠️  Only one rater available — Cohen's κ (H1 vs H2) not computed yet.")
        results["cohen_kappa_h1_h2"] = None

    # ── Teacher pool analysis ─────────────────────────────────────────────
    if teacher_agg:
        print(f"\n── School Teacher Pool (65 raters, {len(teacher_agg)} pairs) ──────────────")

        # Descriptive stats per dimension
        for dim, mean_key, sd_key in [
            ("grade_match",     "gm_mean", "_gm_sd"),
            ("prereq_coverage", "pc_mean", "_pc_sd"),
            ("bloom_fit",       "bf_mean", "_bf_sd"),
        ]:
            vals_mean = [v[dim] for v in teacher_agg.values()]
            vals_sd   = [v[sd_key] for v in teacher_agg.values()]
            grand_mean = round(sum(vals_mean) / len(vals_mean), 3)
            avg_sd     = round(sum(vals_sd) / len(vals_sd), 3)
            print(f"   {DIM_LABELS[dim]:<22}: M={grand_mean:.3f}  avg SD={avg_sd:.3f}")

        # ICC across teacher pool
        if TEACHERS_IND.exists():
            print("   Computing ICC across teacher pool…")
            icc = _compute_teacher_icc(TEACHERS_IND)
            print(f"   ICC (Grade Match):        {icc.get('grade_match', 'N/A'):.3f}")
            print(f"   ICC (Prereq Coverage):    {icc.get('prereq_coverage', 'N/A'):.3f}")
            print(f"   ICC (Bloom Alignment):    {icc.get('bloom_fit', 'N/A'):.3f}")
            icc["overall_mean"] = round(sum(icc[d] for d in DIMS) / len(DIMS), 3)
            print(f"   ICC (Overall mean):       {icc['overall_mean']:.3f}")
            results["icc_teacher_pool"] = icc

        # Pearson r: teacher pool mean vs each expert rater
        print("\n── Pearson r: Teacher pool mean vs Expert raters ───────────────────")
        expert_raters = {k: v for k, v in all_human.items()}
        pearson_teacher_vs_expert: dict = {}
        for expert_name, expert_data in expert_raters.items():
            common = sorted(set(str(p) for p in teacher_agg) & set(str(p) for p in expert_data))
            if len(common) < 5:
                continue
            all_t, all_e = [], []
            for pid in common:
                for dim in DIMS:
                    tv = teacher_agg.get(pid, {}).get(dim)
                    ev = expert_data.get(pid, {}).get(dim)
                    if tv is not None and ev is not None:
                        all_t.append(float(tv))
                        all_e.append(float(ev))
            if len(all_t) < 10:
                continue
            r, p = _pearson(all_t, all_e)
            sig = "***" if p < 0.001 else "**" if p < 0.01 else "*" if p < 0.05 else ""
            print(f"   Teacher pool vs {expert_name:<22}: r = {r:.3f}{sig}  (n={len(common)})")
            pearson_teacher_vs_expert[expert_name] = {"r": round(r, 3), "p": round(p, 4), "n": len(common)}
        results["pearson_teacher_vs_expert"] = pearson_teacher_vs_expert

        # Pearson r: teacher pool mean vs LLM judges
        if llm_judges:
            print("\n── Pearson r: Teacher pool mean vs LLM judges ──────────────────────")
            pearson_teacher_vs_llm: dict = {}
            for judge_name, judge_data in llm_judges.items():
                common = sorted(set(str(p) for p in teacher_agg) & set(str(p) for p in judge_data))
                all_t, all_j = [], []
                for pid in common:
                    for dim in DIMS:
                        tv = teacher_agg.get(pid, {}).get(dim)
                        jv = judge_data.get(pid, {}).get(dim)
                        if tv is not None and jv is not None:
                            all_t.append(float(tv))
                            all_j.append(float(jv))
                if len(all_t) < 10:
                    continue
                r, p = _pearson(all_t, all_j)
                sig = "***" if p < 0.001 else "**" if p < 0.01 else "*" if p < 0.05 else ""
                print(f"   Teacher pool vs {judge_name:<25}: r = {r:.3f}{sig}  (n={len(common)})")
                pearson_teacher_vs_llm[judge_name] = {"r": round(r, 3), "p": round(p, 4)}
            results["pearson_teacher_vs_llm"] = pearson_teacher_vs_llm

    # ── Pearson r: Human vs LLM judges ───────────────────────────────────
    if not llm_judges:
        print("\n── Pearson r: Human vs LLM judges ── (skipped — no judge files)")
        results["pearson_human_vs_llm"] = {}
        results["pearson_avg_human_vs_llm"] = {}
    if llm_judges:
        print("\n── Pearson r: Human vs LLM judges ──────────────────────────────")
    pearson_results = {}

    for human_name, human_data in [("H1", h1_ratings), ("H2", h2_ratings)]:
        if not human_data or not llm_judges:
            continue
        pearson_results[human_name] = {}
        common_h = [p for p in all_pairs if p in human_data]
        print(f"\n  {human_name} ({len(common_h)} pairs):")
        for judge_name, judge_data in llm_judges.items():
            pearson_results[human_name][judge_name] = {}
            for dim in DIMS:
                pairs_ok = [p for p in common_h
                            if human_data[p][dim] is not None
                            and judge_data.get(p, {}).get(dim) is not None]
                hvals = [float(human_data[p][dim])  for p in pairs_ok]
                jvals = [float(judge_data[p][dim]) for p in pairs_ok]
                r, p = _pearson(hvals, jvals)
                pearson_results[human_name][judge_name][dim] = {"r": round(r, 3), "p": round(p, 4)}
            # Overall (flatten all dims)
            all_h, all_j = [], []
            for p_id in common_h:
                for dim in DIMS:
                    hv = human_data[p_id].get(dim)
                    jv = judge_data.get(p_id, {}).get(dim)
                    if hv is not None and jv is not None:
                        all_h.append(float(hv))
                        all_j.append(float(jv))
            r_all, p_all = _pearson(all_h, all_j)
            pearson_results[human_name][judge_name]["overall"] = {"r": round(r_all, 3), "p": round(p_all, 4)}
            sig = "***" if p_all < 0.001 else "**" if p_all < 0.01 else "*" if p_all < 0.05 else ""
            print(f"    {judge_name:<25}: r = {r_all:.3f}{sig}  (n={len(all_h)//3})")

    results["pearson_human_vs_llm"] = pearson_results

    # ── Averaged human vs LLM ─────────────────────────────────────────────
    if h1_ratings and h2_ratings and llm_judges:
        print("\n── Pearson r: Averaged human (H1+H2 mean) vs LLM judges ────────")
        pearson_avg = {}
        common_both = [p for p in all_pairs if p in h1_ratings and p in h2_ratings]
        for judge_name, judge_data in llm_judges.items():
            all_h, all_j = [], []
            for p_id in common_both:
                for dim in DIMS:
                    h1v = h1_ratings[p_id].get(dim)
                    h2v = h2_ratings[p_id].get(dim)
                    jv  = judge_data.get(p_id, {}).get(dim)
                    if h1v is not None and h2v is not None and jv is not None:
                        all_h.append((float(h1v) + float(h2v)) / 2)
                        all_j.append(float(jv))
            r, p = _pearson(all_h, all_j)
            sig = "***" if p < 0.001 else "**" if p < 0.01 else "*" if p < 0.05 else ""
            print(f"  {judge_name:<25}: r = {r:.3f}{sig}  (n={len(all_h)//3})")
            pearson_avg[judge_name] = {"r": round(r, 3), "p": round(p, 4)}
        results["pearson_avg_human_vs_llm"] = pearson_avg

    # ── Suggested weight recalibration ────────────────────────────────────
    if h1_ratings:
        print("\n── Suggested CAS weight recalibration ───────────────────────────")
        print("  (based on κ or inter-rater agreement pattern across dimensions)")
        if results.get("cohen_kappa_h1_h2"):
            kd = results["cohen_kappa_h1_h2"]
            raw = {d: max(kd[d], 0.01) for d in DIMS}
        else:
            # Use H1-vs-best-LLM-judge Pearson r as proxy
            best_judge = "Groq Llama-3.3-70B"
            raw = {}
            for dim in DIMS:
                pairs_ok = [p for p in all_pairs
                            if p in h1_ratings
                            and h1_ratings[p][dim] is not None
                            and llm_judges[best_judge].get(p, {}).get(dim) is not None]
                hv = [float(h1_ratings[p][dim]) for p in pairs_ok]
                jv = [float(llm_judges[best_judge][p][dim]) for p in pairs_ok]
                r, _ = _pearson(hv, jv)
                raw[dim] = max(r, 0.01)

        total = sum(raw.values())
        weights = {d: round(raw[d] / total, 2) for d in DIMS}
        # Force sum=1.00 by adjusting bloom (lowest reliability usually)
        diff = round(1.0 - sum(weights.values()), 2)
        weights["bloom_fit"] = round(weights["bloom_fit"] + diff, 2)
        print(f"  Suggested α (Grade Match):       {weights['grade_match']:.2f}  (current: 0.45)")
        print(f"  Suggested β (Prereq Coverage):   {weights['prereq_coverage']:.2f}  (current: 0.40)")
        print(f"  Suggested γ (Bloom Alignment):   {weights['bloom_fit']:.2f}  (current: 0.15)")
        results["suggested_weights"] = weights

    # ── Manuscript-ready summary ──────────────────────────────────────────
    print("\n" + "=" * 70)
    print("MANUSCRIPT NUMBERS (paste into manuscript)")
    print("=" * 70)

    if results.get("cohen_kappa_pairwise"):
        print(f"\nPairwise Cohen's κ:")
        for pair_label, kd in results["cohen_kappa_pairwise"].items():
            print(f"  {pair_label}:")
            for dim in DIMS:
                print(f"    {DIM_LABELS[dim]:<22}: κ = {kd[dim]:.3f}")
            print(f"    {'Overall mean':<22}: κ = {kd['overall_mean']:.3f}")

    if results.get("fleiss_kappa_human"):
        fk = results["fleiss_kappa_human"]
        n_raters = len(all_human)
        print(f"\nFleiss κ ({n_raters} human raters):")
        for dim in DIMS:
            print(f"  {DIM_LABELS[dim]:<22}: κ = {fk[dim]:.3f}")
        print(f"  {'Overall mean':<22}: κ = {fk['overall_mean']:.3f}")

    if results.get("pearson_avg_human_vs_llm"):
        print(f"\nPearson r (averaged human vs LLM judge):")
        for j, v in results["pearson_avg_human_vs_llm"].items():
            print(f"  {j}: r = {v['r']:.3f}  p = {v['p']:.4f}")

    if results.get("icc_teacher_pool"):
        icc = results["icc_teacher_pool"]
        print(f"\nICC — Teacher pool (65 raters):")
        for dim in DIMS:
            print(f"  {DIM_LABELS[dim]:<22}: ICC = {icc[dim]:.3f}")
        print(f"  {'Overall mean':<22}: ICC = {icc['overall_mean']:.3f}")

    if results.get("pearson_teacher_vs_expert"):
        print(f"\nPearson r (teacher pool mean vs expert raters):")
        for expert, v in results["pearson_teacher_vs_expert"].items():
            print(f"  {expert}: r = {v['r']:.3f}  p = {v['p']:.4f}")

    if results.get("pearson_teacher_vs_llm"):
        print(f"\nPearson r (teacher pool mean vs LLM judge):")
        for j, v in results["pearson_teacher_vs_llm"].items():
            print(f"  {j}: r = {v['r']:.3f}  p = {v['p']:.4f}")

    # ── Write outputs ─────────────────────────────────────────────────────
    OUT_JSON.parent.mkdir(parents=True, exist_ok=True)
    with open(OUT_JSON, "w") as f:
        json.dump(results, f, indent=2)
    print(f"\n💾 JSON → {OUT_JSON}")

    # CSV summary
    with open(OUT_CSV, "w") as f:
        f.write("metric,dimension,value\n")
        if results.get("cohen_kappa_h1_h2"):
            for dim, v in results["cohen_kappa_h1_h2"].items():
                f.write(f"cohen_kappa_h1_h2,{dim},{v}\n")
        for human, jdict in results.get("pearson_human_vs_llm", {}).items():
            for judge, ddict in jdict.items():
                if "overall" in ddict:
                    f.write(f"pearson_{human}_vs_{judge.replace(' ','_')},overall,{ddict['overall']['r']}\n")
        if results.get("pearson_avg_human_vs_llm"):
            for judge, v in results["pearson_avg_human_vs_llm"].items():
                f.write(f"pearson_avg_human_vs_{judge.replace(' ','_')},overall,{v['r']}\n")
    print(f"💾 CSV → {OUT_CSV}")
    print("\n✅ Done.")


if __name__ == "__main__":
    main()
