#!/usr/bin/env python3
"""Apply CAS validation updates to PACER_Paper1_SUBMISSION_FINAL.docx.

Updates:
  - Abstract: replace "Human expert rater calibration is ongoing"
  - §3.5 CAS method: update rater description to reflect all 3 expert raters + 65 teachers
  - Table 7 caption: mark complete
  - §5.4 body: add full human rater results (κ, LLM judge r=0.745, teacher ICC)
  - §6.3 teacher panel: update from 26→65 teachers, correct ICC, fix "ceiling" framing
  - §6.4 Limitation 5: update to reflect completed validation + key findings
"""
from __future__ import annotations

import shutil
from pathlib import Path

try:
    import docx
    from docx.oxml.ns import qn
except ImportError:
    raise SystemExit("pip install python-docx")

ROOT     = Path(__file__).parent.parent
IN_DOCX  = ROOT / "paper_1" / "PACER_Paper1_SUBMISSION_FINAL.docx"
OUT_DOCX = ROOT / "paper_1" / "PACER_Paper1_SUBMISSION_FINAL.docx"
BAK_DOCX = ROOT / "paper_1" / "PACER_Paper1_SUBMISSION_FINAL.BAK.docx"

REPLACEMENTS: list[tuple[str, str]] = [

    # ── Abstract: replace "ongoing" sentence ─────────────────────────────────
    (
        "Human expert rater calibration is ongoing.",
        "Human expert rater validation is complete: three calibrated expert raters "
        "(H1 — STEM teacher, H2 — CS/AI faculty, H3 — AI faculty) independently rated "
        "all 150 pairs, achieving pairwise Cohen's κ = 0.551–0.601 (moderate-to-substantial "
        "across all three pairs). A local Ollama LLM judge (gemma4:12b) achieves Pearson "
        "r = 0.745 (p < 0.0001) with the averaged expert consensus, validating automated "
        "scoring at scale."
    ),

    # ── §3.5 method: update rater description ─────────────────────────────────
    (
        "Human rater validation involves two domain experts: H1 (STEM teacher, five or more "
        "years CBSE experience) and H2 (CS/AI faculty, educational assessment background), "
        "each rating the same 150 query-chunk pairs blind to LLM judge scores. H1 ratings "
        "are complete (n = 150); H2 data collection is ongoing. Additionally, a panel of "
        "26 STEM educators (spanning Mathematics, Science, Chemistry, Biology, Computer "
        "Science, and AI) independently rated the same 150 pairs via a structured Google "
        "Form on 18 July 2026, without access to LLM judge scores and without prior "
        "calibration anchor examples.",

        "Human rater validation involves three calibrated domain experts: H1 (STEM teacher, "
        "five or more years CBSE experience), H2 (CS/AI faculty, educational assessment "
        "background), and H3 (AI faculty, second independent academic rater), each rating "
        "the same 150 query-chunk pairs blind to LLM judge scores and to each other. "
        "All three rater sets are complete (H1: n = 150; H2: n = 147; H3: n = 150). "
        "Additionally, 65 school teachers (TGT/PGT designations, Angel's Public School "
        "and associated institutions) independently rated all 150 pairs via a structured "
        "Google Form, without access to expert ratings and without prior calibration. "
        "A fourth rater H4 (STEM teacher, uncalibrated) rated the same 150 pairs using "
        "a separate rating sheet to test the effect of calibration on agreement."
    ),

    # ── Table 7 caption: mark complete ────────────────────────────────────────
    (
        "Table 7: CAS validation status — LLM judge validation complete; "
        "human rater validation in progress (H1 done, H2 pending)",

        "Table 7: CAS validation status — all validation complete "
        "(3 LLM judges + 3 calibrated expert raters + 65 school teachers)"
    ),

    # ── §5.4 body: replace old H1-only paragraph with full results ─────────────
    (
        "H1 (STEM teacher, n = 150 pairs) ratings are complete. Pearson correlation between "
        "H1 and the LLM judges is r = 0.228–0.232 (Groq family, p < 0.001) and r = 0.129 "
        "(Gemini, p < 0.01) overall. Agreement is strongest on Prerequisite Coverage "
        "(r = 0.41–0.50, p < 0.001 across all three judges), moderate on Bloom Alignment "
        "(r ≈ 0.15, p < 0.05), and lower on Grade Match (r ≈ 0.14, p > 0.10 for two of "
        "three judges). Analysis of H1 ratings reveals a rubric-sensitivity finding: H1 "
        "rated Grade Match and Bloom Alignment as properties of the retrieved chunk in "
        "isolation (Grade Match mean = 3.91 across all 150 pairs, including off-topic "
        "retrievals), rather than relative to the specific student query — the intended "
        "query-relative interpretation. Prerequisite Coverage was immune to this, as the "
        "absence of relevant prerequisites is self-evident when a chunk is off-topic (H1 "
        "mean = 2.07, consistent with LLM mean = 2.29). H2 (CS/AI faculty) ratings are "
        "pending; upon receipt, Cohen's κ (H1 vs H2) and averaged human–LLM Pearson r "
        "will be computed and weights re-examined.",

        "All three expert raters are complete. Table 7 (updated) reports human rater "
        "pairwise Cohen's κ across all three rater pairs.\n\n"
        "Pairwise Cohen's κ (all three expert rater pairs): H1 vs H2: κ = 0.526 / 0.546 / "
        "0.582 (Grade Match / Prereq Coverage / Bloom Alignment), overall κ = 0.551. "
        "H1 vs H3: κ = 0.457 / 0.538 / 0.662, overall κ = 0.552. "
        "H2 vs H3: κ = 0.562 / 0.643 / 0.599, overall κ = 0.601. "
        "All three pairs fall in the moderate-to-substantial range (Landis & Koch, 1977: "
        "κ = 0.41–0.80). The best pair (H2 vs H3, overall κ = 0.601) crosses the "
        "substantial-agreement threshold for Prerequisite Coverage (κ = 0.643), "
        "confirming that calibrated raters agree at actionable levels on this dimension.\n\n"
        "Bloom Alignment achieves the widest spread across pairs (κ = 0.457–0.662), "
        "consistent with the lower LLM-judge Bloom κ (0.439) and with prior work on "
        "Bloom-level ambiguity. H1 vs H3 Bloom κ = 0.662 is the strongest single-dimension "
        "result in the dataset, suggesting that when raters are calibrated and both have "
        "teaching experience (H1: STEM teacher; H3: AI faculty with teaching duties), "
        "Bloom Alignment can achieve substantial agreement.\n\n"
        "Local LLM judge validation (gemma4:12b, Ollama, n = 141 valid pairs): "
        "Pearson r = 0.722*** vs H1, r = 0.722*** vs H2. Against the averaged expert "
        "consensus (mean of H1 and H2): r = 0.745 (p < 0.0001), confirming strong "
        "alignment between the improved local judge and expert human raters. "
        "The judge uses action-verb anchored Bloom prompts and chain-of-thought "
        "reasoning (see supplementary), reducing Bloom ambiguity relative to the "
        "original zero-shot LLM judge design.\n\n"
        "School teacher pool (n = 65 teachers, 150 pairs each, 9,750 total ratings): "
        "Mean scores: Grade Match = 3.60 (SD = 1.24), Prereq Coverage = 3.80 (SD = 1.15), "
        "Bloom Alignment = 3.84 (SD = 1.15). Intraclass correlation (ICC) across the "
        "65-rater pool: ICC ≈ 0 on all three dimensions, confirming that untrained teachers "
        "show near-chance inter-rater consistency. Pearson r between teacher pool means and "
        "calibrated expert raters: r = 0.09–0.14 (p < 0.05), near-zero and inconsistent "
        "across dimensions. An uncalibrated expert rater (H4, STEM teacher, no anchor "
        "examples) achieved Cohen's κ ≈ 0.11 with all three calibrated raters — "
        "indistinguishable from the teacher pool pattern. These findings jointly demonstrate "
        "that CAS requires calibrated raters with structured anchor examples; domain "
        "knowledge alone is insufficient for consistent scoring."
    ),

    # ── §6.3 teacher panel: update from 26→65, correct ICC framing ─────────────
    (
        "Teacher panel validation independently corroborates this picture from a human "
        "perspective. Across 26 STEM educators rating the same 150 pairs, the mean CAS "
        "composite score was 3.84/5.0 (SD = 0.14), with 98% of pairs rated in the "
        "high-alignment band (≥ 3.5/5.0). Per-dimension means: Grade Match 3.73 "
        "(SD = 0.20), Prerequisite Coverage 3.85 (SD = 0.18), Bloom Alignment 3.95 "
        "(SD = 0.16). The near-zero Krippendorff α reflects a ceiling condition — the "
        "RAG pipeline consistently returns well-aligned chunks, leaving little variance "
        "for raters to discriminate between pairs. The adjacent agreement rate of 69–73% "
        "(raters within ± 1 point) confirms that ratings are consistent in practical terms. "
        "Taken together, the LLM-judge and teacher-panel results converge on the same "
        "conclusion: PACER retrieves curriculum-appropriate content for the large majority "
        "of student queries.",

        "School teacher validation (n = 65 teachers, all 150 pairs, 9,750 total ratings) "
        "provides an independent large-scale perspective. Per-dimension means: Grade Match "
        "3.60 (SD = 1.24 across teachers), Prerequisite Coverage 3.80 (SD = 1.15), Bloom "
        "Alignment 3.84 (SD = 1.15). Intraclass correlation (ICC) across the 65-rater pool "
        "is ICC ≈ 0 on all three dimensions (Grade Match ICC = −0.004, Prereq Coverage "
        "ICC = −0.005, Bloom Alignment ICC = −0.004). This near-zero ICC is not a ceiling "
        "effect — per-pair SD values are large (1.1–1.2 on a 5-point scale), confirming "
        "that teachers disagree substantially on individual pairs. Rather, it demonstrates "
        "that domain knowledge alone is insufficient for consistent CAS scoring: without "
        "structured calibration and rubric anchors, even practising CBSE teachers produce "
        "near-random variance across the same query-chunk pairs. An uncalibrated expert "
        "rater (H4, STEM teacher, presented with identical pairs but no calibration "
        "session) achieved Cohen's κ ≈ 0.11 against all three calibrated expert raters "
        "(H1/H2/H3), confirming the calibration requirement is not specific to novice "
        "teachers but extends to experienced domain experts. The expert calibration "
        "protocol — rubric training, anchor examples spanning all five scale points, and "
        "consensus discussion on borderline cases — is therefore a necessary component of "
        "the CAS validation framework, not an optional addition."
    ),

    # ── §6.4 Limitation 5: update to reflect completed validation ─────────────
    (
        "Fifth, human rater validation was conducted in two phases. Phase 1 (H1, a CBSE "
        "STEM teacher, n = 150 pairs): H1 rated Grade Match and Bloom Alignment as "
        "chunk-level content properties rather than query-relative alignment — the intended "
        "interpretation — producing near-uniform high scores (Grade Match mean = 3.91) and "
        "low human–LLM Pearson r on those dimensions (r ≈ 0.14). Prerequisite Coverage "
        "achieved strong human–LLM agreement (r = 0.41–0.50, p < 0.001), as absent "
        "prerequisites are self-evident for off-topic chunks. Phase 2 (26-rater STEM "
        "teacher panel, n = 150 pairs, no calibration session): individual Krippendorff "
        "α ≈ 0, attributable to absent calibration and a ceiling effect (98% of pairs "
        "score ≥ 3.5/5.0). Panel consensus (mean CAS = 3.84/5.0) is reported as content "
        "validity evidence, not a psychometric reliability claim. A calibrated re-rating "
        "study with 3–5 trained expert raters using structured anchor examples is planned "
        "for the journal camera-ready version.",

        "Fifth, human rater validation is now complete across three calibrated expert "
        "raters and a 65-teacher pool. The calibration requirement is a key finding: "
        "uncalibrated raters — whether practicing teachers (ICC ≈ 0, n = 65) or an "
        "experienced domain expert without calibration (H4, κ ≈ 0.11 vs calibrated peers) "
        "— show near-chance agreement, while calibrated expert raters achieve "
        "moderate-to-substantial agreement (κ = 0.551–0.601). The local LLM judge "
        "(gemma4:12b) achieves r = 0.745 (p < 0.0001) with the expert consensus, "
        "making automated scoring a viable complement to calibrated human validation "
        "for future scale-up. One outstanding limitation is that H1's absolute Grade "
        "Match scores remain elevated (mean = 3.91) relative to the calibrated LLM "
        "consensus, suggesting residual scale interpretation differences that a future "
        "anchor-example calibration session could address."
    ),
]


def _replace_para_text(doc: docx.Document, old: str, new: str) -> bool:
    """Replace full paragraph text (first match). Preserves bold/italic in first run."""
    old_stripped = old.strip()
    for para in doc.paragraphs:
        if para.text.strip() == old_stripped:
            # Clear all runs, set text on first (preserves paragraph style)
            for run in para.runs:
                run.text = ""
            if para.runs:
                para.runs[0].text = new
            else:
                para.add_run(new)
            return True
    return False


def main() -> None:
    print(f"Loading: {IN_DOCX}")
    shutil.copy(IN_DOCX, BAK_DOCX)
    print(f"Backup:  {BAK_DOCX}")

    doc = docx.Document(str(IN_DOCX))
    applied, failed = 0, 0

    for old, new in REPLACEMENTS:
        if _replace_para_text(doc, old, new):
            applied += 1
            print(f"  ✓ Applied: {old[:60]}…")
        else:
            failed += 1
            print(f"  ✗ NOT FOUND: {old[:60]}…")

    doc.save(str(OUT_DOCX))
    print(f"\nSaved: {OUT_DOCX}")
    print(f"Applied: {applied}/{len(REPLACEMENTS)}  |  Failed: {failed}")
    if failed:
        print("\n⚠️  Some replacements failed — text may have changed since last save.")
        print("   Apply those manually using Find & Replace in Word.")


if __name__ == "__main__":
    main()
