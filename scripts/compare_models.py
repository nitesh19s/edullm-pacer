#!/usr/bin/env python3
"""Model comparison script for PACER research.

Retrieves chunks ONCE per question (using the baseline bge pipeline) then
runs all three generation models on the same chunks. Outputs a CSV with
blank human-rating columns ready for annotation.

Usage:
    python scripts/compare_models.py \\
        --questions data/benchmark/sample_questions.csv \\
        --output    results/model_comparison.csv

Input CSV columns (required):
    question_id, language, grade, subject, question, reference_answer

Output CSV adds:
    gemma4_12b_answer, gemma4_12b_latency_ms,
    gemma4_e4b_answer,  gemma4_e4b_latency_ms,
    ornith_9b_answer,   ornith_9b_latency_ms,
    faithfulness_gemma4_12b, grade_fit_gemma4_12b,   (blank — for human raters)
    faithfulness_gemma4_e4b, grade_fit_gemma4_e4b,
    faithfulness_ornith_9b,  grade_fit_ornith_9b,
    retrieved_chunk_ids  (same for all models — retrieval is shared)

Resumable: rows already in the output CSV are skipped.

Guarantees:
    - Retrieval is performed exactly once per question.
    - Every model receives the identical prompt.
    - No questions, answers, or ratings are invented.
    - No personal data is written.
"""
from __future__ import annotations

import argparse
import csv
import os
import sys
import time
from pathlib import Path

# Allow running from repo root without installing the package.
sys.path.insert(0, str(Path(__file__).parents[1] / "backend" / "src"))

from edullm_pacer.generation.ollama_generator import OllamaGenerator
from edullm_pacer.generation.prompt import build_rag_prompt
from edullm_pacer.schemas import Query
from edullm_pacer.utils.logging import get_logger

logger = get_logger(__name__)

MODELS = [
    ("gemma4:12b",    "gemma4_12b"),
    ("gemma4:e4b",    "gemma4_e4b"),
    ("ornith-1.5:9b", "ornith_9b"),
]

OUTPUT_COLUMNS = [
    "question_id", "language", "grade", "subject", "question", "reference_answer",
    "retrieved_chunk_ids",
    "gemma4_12b_answer", "gemma4_12b_latency_ms",
    "gemma4_e4b_answer",  "gemma4_e4b_latency_ms",
    "ornith_9b_answer",   "ornith_9b_latency_ms",
    # Human-rating columns — left blank, filled by annotators.
    "faithfulness_gemma4_12b", "grade_fit_gemma4_12b",
    "faithfulness_gemma4_e4b", "grade_fit_gemma4_e4b",
    "faithfulness_ornith_9b",  "grade_fit_ornith_9b",
]

HUMAN_RATING_COLS = [
    "faithfulness_gemma4_12b", "grade_fit_gemma4_12b",
    "faithfulness_gemma4_e4b", "grade_fit_gemma4_e4b",
    "faithfulness_ornith_9b",  "grade_fit_ornith_9b",
]


def _load_pipeline():  # type: ignore[no-untyped-def]
    """Load the baseline bge RAG pipeline (retrieval only, no generator)."""
    from edullm_pacer.embeddings import SentenceTransformerEmbedder
    from edullm_pacer.generation.dummy import DummyGenerator
    from edullm_pacer.chunkers import get_chunker
    from edullm_pacer.pipeline import RAGPipeline
    from edullm_pacer.schemas import ChunkingStrategy
    from edullm_pacer.retrieval.faiss_retriever import FaissRetriever

    embedder_model = os.getenv(
        "EDULLM_EMBEDDER_MODEL", "sentence-transformers/all-MiniLM-L6-v2"
    )
    embedder = SentenceTransformerEmbedder(model_name=embedder_model)
    chunker = get_chunker(ChunkingStrategy("educational"))
    pipeline = RAGPipeline(
        chunker=chunker,
        embedder=embedder,
        generator=DummyGenerator(),
        top_k=5,
    )

    index_dir = Path(os.getenv("EDULLM_INDEX_DIR", "data/index"))
    if (index_dir / "meta.json").exists():
        pipeline.retriever = FaissRetriever.load(index_dir, embedder)
        logger.info(f"Loaded index from {index_dir} ({len(pipeline):,} chunks)")
    else:
        logger.error(f"No index found at {index_dir}. Run the indexing script first.")
        sys.exit(1)

    return pipeline


def _load_done_ids(output_path: Path) -> set[str]:
    """Return question_ids already written to the output CSV."""
    if not output_path.exists():
        return set()
    done: set[str] = set()
    with output_path.open(newline="", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            if row.get("question_id"):
                done.add(row["question_id"])
    logger.info(f"Resuming — {len(done)} question(s) already done")
    return done


def _retrieve_chunks(pipeline, row: dict) -> tuple[list, str]:  # type: ignore[no-untyped-def]
    """Retrieve top-k chunks for a question. Returns (chunks, comma-joined ids)."""
    q = Query(
        query_id=row["question_id"],
        text=row["question"],
    )
    result = pipeline.retriever.retrieve(q, k=5)
    chunks = [r.chunk for r in result.retrieved]
    chunk_ids = ",".join(c.chunk_id for c in chunks)
    return chunks, chunk_ids


def _run_model(
    generator: OllamaGenerator,
    query_text: str,
    chunks: list,
) -> tuple[str, float]:
    """Run a single model on shared chunks. Returns (answer, latency_ms)."""
    q = Query(query_id="compare", text=query_text)
    prompt = build_rag_prompt(q, chunks)
    out = generator.generate(prompt, max_tokens=2048)
    return out.text, out.latency_ms or 0.0


def main() -> None:
    parser = argparse.ArgumentParser(description="Compare Ollama generation models on NCERT questions")
    parser.add_argument("--questions", required=True, help="Input CSV path")
    parser.add_argument("--output",    required=True, help="Output CSV path")
    parser.add_argument("--top-k",     type=int, default=5, help="Retrieval depth (default 5)")
    args = parser.parse_args()

    questions_path = Path(args.questions)
    output_path    = Path(args.output)

    if not questions_path.exists():
        logger.error(f"Questions file not found: {questions_path}")
        sys.exit(1)

    output_path.parent.mkdir(parents=True, exist_ok=True)
    done_ids = _load_done_ids(output_path)

    # Load questions.
    with questions_path.open(newline="", encoding="utf-8") as f:
        questions = list(csv.DictReader(f))

    required = {"question_id", "language", "grade", "subject", "question", "reference_answer"}
    missing  = required - set(questions[0].keys()) if questions else set()
    if missing:
        logger.error(f"Input CSV is missing columns: {missing}")
        sys.exit(1)

    # Load retrieval pipeline (bge baseline — do not change).
    logger.info("Loading baseline retrieval pipeline…")
    pipeline = _load_pipeline()

    # Instantiate generators once.
    generators: dict[str, OllamaGenerator] = {}
    for model_tag, _ in MODELS:
        try:
            generators[model_tag] = OllamaGenerator(model_name=model_tag)
        except Exception as exc:
            logger.error(f"Cannot load generator for {model_tag}: {exc}")
            sys.exit(1)

    # Open output for appending.
    write_header = not output_path.exists() or output_path.stat().st_size == 0
    out_file = output_path.open("a", newline="", encoding="utf-8")
    writer = csv.DictWriter(out_file, fieldnames=OUTPUT_COLUMNS)
    if write_header:
        writer.writeheader()

    total = len(questions)
    skipped = 0

    try:
        for idx, row in enumerate(questions, start=1):
            qid = row["question_id"]

            if qid in done_ids:
                skipped += 1
                continue

            logger.info(f"[{idx}/{total}] {qid} — {row['subject']} / grade {row['grade']}")

            # Retrieve once — shared by all models.
            try:
                chunks, chunk_ids = _retrieve_chunks(pipeline, row)
            except Exception as exc:
                logger.error(f"Retrieval failed for {qid}: {exc}")
                continue

            out_row: dict = {
                "question_id":      qid,
                "language":         row.get("language", ""),
                "grade":            row.get("grade", ""),
                "subject":          row.get("subject", ""),
                "question":         row["question"],
                "reference_answer": row["reference_answer"],
                "retrieved_chunk_ids": chunk_ids,
            }
            # Blank human-rating columns.
            for col in HUMAN_RATING_COLS:
                out_row[col] = ""

            # Run each model.
            for model_tag, col_prefix in MODELS:
                gen = generators[model_tag]
                try:
                    answer, latency = _run_model(gen, row["question"], chunks)
                except Exception as exc:
                    logger.error(f"  {model_tag} failed: {exc}")
                    answer, latency = f"ERROR: {exc}", 0.0
                out_row[f"{col_prefix}_answer"]     = answer
                out_row[f"{col_prefix}_latency_ms"] = round(latency, 1)
                logger.info(f"  {model_tag}: {latency:.0f} ms")

            writer.writerow(out_row)
            out_file.flush()
    finally:
        out_file.close()

    logger.info(
        f"Done. {total - skipped - len(done_ids)} new rows written, "
        f"{skipped} skipped (already done). Output: {output_path}"
    )


if __name__ == "__main__":
    main()
