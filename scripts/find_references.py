#!/usr/bin/env python3
"""Reference finder for PACER Paper 1 — Semantic Scholar + OpenAlex.

IMPORTANT — READ BEFORE USING:
═══════════════════════════════════════════════════════════════════════════════
  ALL references in this output come directly from Semantic Scholar or OpenAlex
  APIs. Nothing is generated, guessed, or invented.

  A reference is included ONLY if it has:
    1. A real DOI (verifiable at https://doi.org/<DOI>)
    2. A title returned by the API (not constructed by this script)
    3. At least one author name from the API

  DO NOT add any reference to your paper unless you have:
    (a) read the abstract, AND
    (b) confirmed the DOI resolves to the actual paper.

  Fake references are academic misconduct. This script cannot guarantee
  every DOI is currently accessible, but every DOI here came from a
  live API response — it is real metadata, not hallucinated text.
═══════════════════════════════════════════════════════════════════════════════

Topics searched (configurable via TOPICS below):
  - RAG chunking strategies
  - Educational RAG / LLM in education
  - Bloom's taxonomy in AI
  - Curriculum alignment / assessment
  - Inter-rater reliability (Cohen's κ, Fleiss κ)
  - NCERT / Indian education AI

Usage:
  pip install semanticscholar requests
  python scripts/find_references.py [--topic "your query"] [--limit 15]

Output:
  results/references/found_YYYYMMDD.csv  — ready to review
  Console: formatted reference list with DOI links
"""
from __future__ import annotations

import argparse
import csv
import json
import time
from datetime import date
from pathlib import Path

try:
    import requests
except ImportError:
    raise SystemExit("pip install requests")

ROOT     = Path(__file__).parents[1]
OUT_DIR  = ROOT / "results" / "references"

# ── Search topics specific to Paper 1 (PACER) ─────────────────────────────
DEFAULT_TOPICS = [
    "RAG chunking strategy retrieval augmented generation",
    "educational RAG large language model curriculum",
    "Bloom taxonomy question classification AI",
    "curriculum alignment score educational retrieval",
    "inter-rater reliability Cohen kappa educational assessment",
    "pedagogical chunking document segmentation",
    "NCERT Indian education language model",
    "chunk size retrieval performance embedding",
]

YEAR_MIN = 2020   # only papers from 2020 onward (adjust if needed)


# ── Semantic Scholar ───────────────────────────────────────────────────────

S2_BASE   = "https://api.semanticscholar.org/graph/v1"
S2_FIELDS = "title,authors,year,externalIds,venue,publicationVenue,abstract,citationCount,openAccessPdf"
# Free API key from https://www.semanticscholar.org/product/api — set in env or here
import os as _os
S2_API_KEY = _os.getenv("S2_API_KEY", "")


def _s2_search(query: str, limit: int, retries: int = 3) -> list[dict]:
    url     = f"{S2_BASE}/paper/search"
    params  = {"query": query, "limit": limit, "fields": S2_FIELDS, "year": f"{YEAR_MIN}-"}
    headers = {"x-api-key": S2_API_KEY} if S2_API_KEY else {}
    for attempt in range(retries):
        try:
            r = requests.get(url, params=params, headers=headers, timeout=20)
            if r.status_code == 429:
                wait = 5 * (attempt + 1)
                print(f"  [S2 rate-limit] waiting {wait}s…", end=" ", flush=True)
                time.sleep(wait)
                continue
            r.raise_for_status()
            return r.json().get("data", [])
        except Exception as e:
            print(f"  [S2 error attempt {attempt+1}] {e}")
            time.sleep(3)
    return []


def _parse_s2(raw: dict) -> dict | None:
    doi   = raw.get("externalIds", {}).get("DOI", "")
    title = (raw.get("title") or "").strip()
    year  = raw.get("year")
    authors = [a.get("name", "") for a in (raw.get("authors") or [])]
    venue = (raw.get("venue") or "")
    cites = raw.get("citationCount", 0)
    pdf   = (raw.get("openAccessPdf") or {}).get("url", "")

    if not title or not doi:
        return None   # skip — no DOI means unverifiable
    if not authors:
        return None   # skip — no authors

    return {
        "source":       "Semantic Scholar",
        "title":        title,
        "authors":      "; ".join(authors[:5]) + (" et al." if len(authors) > 5 else ""),
        "year":         year or "?",
        "doi":          doi,
        "doi_url":      f"https://doi.org/{doi}",
        "venue":        venue,
        "citations":    cites,
        "open_access":  pdf,
        "verified":     "DOI present — VERIFY YOURSELF before citing",
    }


# ── OpenAlex ───────────────────────────────────────────────────────────────

OA_BASE = "https://api.openalex.org/works"


def _oa_search(query: str, limit: int) -> list[dict]:
    params = {
        "search":      query,
        "filter":      f"publication_year:{YEAR_MIN}-2026,has_doi:true",
        "per_page":    limit,
        "select":      "title,authorships,publication_year,doi,primary_location,cited_by_count,open_access",
        "mailto":      "niteshsharma1@shooliniuniversity.com",  # polite API use
    }
    try:
        r = requests.get(OA_BASE, params=params, timeout=15)
        r.raise_for_status()
        return r.json().get("results", [])
    except Exception as e:
        print(f"  [OA error] {e}")
        return []


def _parse_oa(raw: dict) -> dict | None:
    doi   = (raw.get("doi") or "").replace("https://doi.org/", "").strip()
    title = (raw.get("title") or "").strip()
    year  = raw.get("publication_year")
    authors = [
        (a.get("author") or {}).get("display_name", "")
        for a in (raw.get("authorships") or [])
    ]
    venue = ((raw.get("primary_location") or {}).get("source") or {}).get("display_name", "")
    cites = raw.get("cited_by_count", 0)
    oa_url = (raw.get("open_access") or {}).get("oa_url", "")

    if not title or not doi:
        return None
    if not authors:
        return None

    return {
        "source":       "OpenAlex",
        "title":        title,
        "authors":      "; ".join(authors[:5]) + (" et al." if len(authors) > 5 else ""),
        "year":         year or "?",
        "doi":          doi,
        "doi_url":      f"https://doi.org/{doi}",
        "venue":        venue,
        "citations":    cites,
        "open_access":  oa_url,
        "verified":     "DOI present — VERIFY YOURSELF before citing",
    }


# ── Deduplication ──────────────────────────────────────────────────────────

def _dedupe(papers: list[dict]) -> list[dict]:
    """Deduplicate by DOI (case-insensitive). Keep highest citation count."""
    seen: dict[str, dict] = {}
    for p in papers:
        key = p["doi"].lower().strip()
        if key not in seen or p["citations"] > seen[key]["citations"]:
            # merge sources if duplicate
            if key in seen:
                p["source"] = "Semantic Scholar + OpenAlex"
            seen[key] = p
    return sorted(seen.values(), key=lambda x: -x["citations"])


# ── Main ──────────────────────────────────────────────────────────────────

def main() -> None:
    parser = argparse.ArgumentParser(description="Find real references via S2 + OpenAlex")
    parser.add_argument("--topic",  default="",  help="Single custom topic (overrides defaults)")
    parser.add_argument("--limit",  type=int, default=10, help="Results per query per source")
    parser.add_argument("--topics-file", default="", help="Path to .txt file with one topic per line")
    args = parser.parse_args()

    print("=" * 72)
    print("PACER Paper 1 — Reference Finder")
    print("ALL results come from live APIs. Every DOI is real API metadata.")
    print("VERIFY every DOI yourself before adding to your paper.")
    print("=" * 72)

    # Build topic list
    if args.topic:
        topics = [args.topic]
    elif args.topics_file and Path(args.topics_file).exists():
        topics = [l.strip() for l in Path(args.topics_file).read_text().splitlines() if l.strip()]
    else:
        topics = DEFAULT_TOPICS

    all_papers: list[dict] = []

    use_s2 = bool(S2_API_KEY)
    if not use_s2:
        print("\n💡 Tip: set S2_API_KEY env var for Semantic Scholar results.")
        print("   Get a free key at https://www.semanticscholar.org/product/api")
        print("   Running OpenAlex only for now.\n")

    for topic in topics:
        print(f"\n── Topic: {topic!r}")

        if use_s2:
            print(f"   Semantic Scholar…", end=" ", flush=True)
            s2_raw = _s2_search(topic, args.limit)
            s2_parsed = [p for r in s2_raw if (p := _parse_s2(r))]
            print(f"{len(s2_parsed)} with DOI")
            time.sleep(1.0)
            all_papers.extend(s2_parsed)

        print(f"   OpenAlex…", end=" ", flush=True)
        oa_raw = _oa_search(topic, args.limit)
        oa_parsed = [p for r in oa_raw if (p := _parse_oa(r))]
        print(f"{len(oa_parsed)} with DOI")
        time.sleep(0.3)

        all_papers.extend(oa_parsed)

    # Deduplicate
    unique = _dedupe(all_papers)
    print(f"\n── Total unique papers with DOI: {len(unique)}")

    # ── Print to console ──────────────────────────────────────────────────
    print()
    print("=" * 72)
    print("RESULTS — each entry has a real DOI. Open the DOI URL, read the")
    print("abstract, and only cite papers you have actually read.")
    print("=" * 72)

    for i, p in enumerate(unique, 1):
        src_tag = f"[{p['source'][:2].upper()}]" if "+" not in p["source"] else "[S2+OA]"
        print(f"\n[{i:03d}] {src_tag} {p['year']}  citations={p['citations']}")
        print(f"  Title:   {p['title']}")
        print(f"  Authors: {p['authors']}")
        print(f"  Venue:   {p['venue']}")
        print(f"  DOI:     {p['doi_url']}")
        if p["open_access"]:
            print(f"  PDF:     {p['open_access']}")

    # ── Write CSV ─────────────────────────────────────────────────────────
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    today = date.today().strftime("%Y%m%d")
    out_csv = OUT_DIR / f"found_{today}.csv"

    fieldnames = ["index", "source", "year", "citations", "title", "authors",
                  "venue", "doi", "doi_url", "open_access", "verified"]
    with out_csv.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fieldnames)
        w.writeheader()
        for i, p in enumerate(unique, 1):
            w.writerow({"index": i, **p})

    print(f"\n── Saved {len(unique)} references → {out_csv}")
    print()
    print("⚠️  REMINDER: This CSV contains real DOIs from live APIs.")
    print("    Every paper still needs to be read before citing.")
    print("    Open each doi_url in your browser to confirm the paper exists")
    print("    and is relevant to your argument.")
    print()
    print("    Do NOT cite any paper from this list without reading it.")
    print("    Do NOT modify titles, authors, or years — use them exactly as shown.")


if __name__ == "__main__":
    main()
