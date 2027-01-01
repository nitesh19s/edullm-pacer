#!/usr/bin/env python3
"""CAS LLM Judge — rates question-chunk pairs on three dimensions.

Improvements over original:
  - Action-verb anchors for Bloom classification (reduces judge disagreement)
  - Chain-of-thought step before the final rating
  - Explicit boundary examples for adjacent-level confusion
  - Temperature 0, seed 42 for reproducibility

Dimensions (1–5 scale):
  grade_match      — does the chunk difficulty match the question's grade level?
  prereq_coverage  — does the chunk cover the prerequisite knowledge needed?
  bloom_fit        — does the chunk support the Bloom level the question requires?

Input:  data/labels/cas_calibration_pairs.jsonl
Output: data/labels/cas_ollama_ratings.jsonl  (one record per pair)

Usage:
    python scripts/run_cas_llm_judge.py [--model gemma4:12b] [--out data/labels/cas_ollama_ratings.jsonl]
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import time
from pathlib import Path

ROOT = Path(__file__).parents[1]
sys.path.insert(0, str(ROOT / "backend" / "src"))

PAIRS_PATH = ROOT / "data" / "labels" / "cas_calibration_pairs.jsonl"
DEFAULT_OUT = ROOT / "data" / "labels" / "cas_ollama_ratings.jsonl"
DEFAULT_MODEL = "gemma4:12b"

# ── Improved judge prompt ─────────────────────────────────────────────────────

SYSTEM_PROMPT = """You are an expert educational assessment evaluator for Indian NCERT/CBSE curriculum.
You will rate a (student question, retrieved chunk) pair on three dimensions using a 1–5 scale.
Be precise and consistent. Think step by step before giving ratings."""

# Action-verb anchors to reduce Bloom ambiguity
BLOOM_ANCHORS = """
BLOOM TAXONOMY — Classification Guide (use this strictly):

REMEMBER (1):  Questions using: list, name, recall, identify, state, define, write down, give the value/formula/unit
  Example: "Name three types of rocks." / "What is the SI unit of force?"

UNDERSTAND (2): Questions using: explain, describe, summarise, interpret, how does, why does, give an example, what are the reasons/causes
  RULE: "Explain WHY" = UNDERSTAND, not ANALYZE
  Example: "Explain why ice floats on water." / "Describe the water cycle."

APPLY (3): Questions using: calculate, compute, solve, find, determine, show that, prove, verify, simplify, draw a graph, use the formula
  Example: "Calculate the area of a circle with radius 5cm." / "Solve: 2x + 3 = 11"

ANALYZE (4): Questions using: compare, contrast, distinguish, differentiate, examine, relate, classify, what is the relationship/difference, how are X and Y different/similar
  RULE: "Compare AND explain implications" = ANALYZE; "List differences" alone = UNDERSTAND
  Example: "Distinguish between mitosis and meiosis." / "Compare advantages and disadvantages of solar energy."

EVALUATE (5): Questions using: evaluate, assess, judge, justify, defend, argue, critique, do you think, in your opinion, should, would you recommend
  Example: "Do you think crop rotation is beneficial? Justify." / "Assess the impact of deforestation."

CREATE (6): Questions using: design, propose, formulate, plan, compose, invent, construct, write a program/algorithm
  Example: "Design a water conservation plan for your school." / "Propose a solution to reduce air pollution."

ADJACENT-LEVEL RULES (most common errors):
  - "Explain the difference" → UNDERSTAND (not ANALYZE) unless the question asks for implications
  - "List and explain" → UNDERSTAND
  - "Calculate using" → APPLY (not REMEMBER even if formula recall needed)
  - "Do you think X is better?" → EVALUATE (not ANALYZE)
"""

RATING_PROMPT_TEMPLATE = """Grade Level: {grade}
Expected Bloom Level: {bloom}

STUDENT QUESTION:
{question}

RETRIEVED NCERT CHUNK:
{chunk}

---
{bloom_anchors}

STEP 1 — Think through each dimension:

Grade Match (1–5): Does the chunk's vocabulary, complexity, and content depth match a {grade} student?
  5 = perfectly appropriate  |  3 = somewhat appropriate  |  1 = completely mismatched

Prereq Coverage (1–5): Does the chunk contain the prerequisite knowledge needed to answer the question?
  5 = all prerequisites covered  |  3 = partial coverage  |  1 = no relevant prerequisites

Bloom Fit (1–5): Does the chunk support the cognitive level this question requires ({bloom})?
  Refer to the Bloom guide above.
  5 = chunk perfectly supports this Bloom level  |  3 = partial fit  |  1 = no fit

STEP 2 — Output ONLY this JSON (no explanation after):
{{"grade_match": <1-5>, "prereq_coverage": <1-5>, "bloom_fit": <1-5>, "reasoning": "<one sentence>"}}"""


def _build_prompt(pair: dict) -> str:
    return RATING_PROMPT_TEMPLATE.format(
        grade=pair.get("query_grade", "unknown"),
        bloom=pair.get("query_bloom", "unknown"),
        question=pair["query_text"][:500],
        chunk=pair["chunk_text"][:800],
        bloom_anchors=BLOOM_ANCHORS,
    )


def _parse_ratings(text: str) -> dict | None:
    """Extract JSON ratings from model output (handles think blocks)."""
    # Strip <think>...</think>
    text = re.sub(r"<think>.*?</think>", "", text, flags=re.DOTALL).strip()
    # Find JSON object
    m = re.search(r'\{[^{}]*"grade_match"[^{}]*\}', text, re.DOTALL)
    if not m:
        return None
    try:
        d = json.loads(m.group())
        return {
            "grade_match":     int(d["grade_match"]),
            "prereq_coverage": int(d["prereq_coverage"]),
            "bloom_fit":       int(d["bloom_fit"]),
            "reasoning":       str(d.get("reasoning", "")),
        }
    except (KeyError, ValueError, json.JSONDecodeError):
        return None


def _call_ollama(model: str, prompt: str, timeout: int = 180) -> str:
    import httpx
    body = {
        "model": model,
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user",   "content": prompt},
        ],
        "stream": True,
        "options": {"temperature": 0, "seed": 42, "num_predict": 2048},
    }
    parts: list[str] = []
    with httpx.Client(timeout=timeout) as client:
        with client.stream("POST", "http://localhost:11434/api/chat", json=body) as resp:
            for line in resp.iter_lines():
                if not line:
                    continue
                try:
                    c = json.loads(line)
                    content = c.get("message", {}).get("content", "")
                    if content:
                        parts.append(content)
                except json.JSONDecodeError:
                    continue
    return "".join(parts)


def main() -> None:
    parser = argparse.ArgumentParser(description="Run CAS LLM judge with improved Bloom prompt")
    parser.add_argument("--model",  default=DEFAULT_MODEL, help="Ollama model tag")
    parser.add_argument("--input",  default=str(PAIRS_PATH), help="Calibration pairs JSONL")
    parser.add_argument("--out",    default=str(DEFAULT_OUT), help="Output JSONL path")
    parser.add_argument("--limit",  type=int, default=0, help="Process only N pairs (0=all)")
    args = parser.parse_args()

    pairs_path = Path(args.input)
    out_path   = Path(args.out)

    pairs = [json.loads(l) for l in pairs_path.read_text().splitlines() if l.strip()]
    if args.limit:
        pairs = pairs[:args.limit]

    # Resume: skip already-done pair_ids
    done: set[str] = set()
    if out_path.exists():
        for line in out_path.read_text().splitlines():
            try:
                done.add(json.loads(line)["pair_id"])
            except (KeyError, json.JSONDecodeError):
                pass
    if done:
        print(f"Resuming — {len(done)} pairs already rated")

    out_path.parent.mkdir(parents=True, exist_ok=True)

    errors = 0
    with out_path.open("a") as fout:
        for i, pair in enumerate(pairs, 1):
            pid = str(pair["pair_id"])
            if pid in done:
                continue

            prompt = _build_prompt(pair)
            t0 = time.perf_counter()
            try:
                raw = _call_ollama(args.model, prompt)
            except Exception as e:
                print(f"  [{i}/{len(pairs)}] ERROR calling Ollama: {e}")
                errors += 1
                continue

            elapsed = round((time.perf_counter() - t0) * 1000)
            ratings = _parse_ratings(raw)

            if ratings is None:
                print(f"  [{i}/{len(pairs)}] PARSE FAIL — raw: {repr(raw[:200])}")
                errors += 1
                # Write error record so we can skip on resume
                fout.write(json.dumps({
                    "pair_id": pid, "grade_match": None,
                    "prereq_coverage": None, "bloom_fit": None,
                    "error": "parse_fail", "raw": raw[:300],
                }) + "\n")
                continue

            record = {"pair_id": pid, **ratings, "latency_ms": elapsed, "model": args.model}
            fout.write(json.dumps(record) + "\n")
            fout.flush()

            print(f"  [{i}/{len(pairs)}] {pid:>4} | "
                  f"GM={ratings['grade_match']} PC={ratings['prereq_coverage']} "
                  f"BF={ratings['bloom_fit']} | {elapsed}ms | {ratings['reasoning'][:60]}")

    print(f"\nDone. Errors: {errors}/{len(pairs)}. Output: {out_path}")


if __name__ == "__main__":
    main()
