"""FastAPI server exposing the RAG pipeline.

Endpoints:
    GET  /                 - health check
    GET  /api/stats        - basic system stats for the UI's stats panel
    POST /api/query        - answer a query, returns text + cited sources
    GET  /api/chunkers     - list available chunking strategies
    POST /api/reindex      - rebuild index with a different chunker (dev use)

This is deliberately minimal. It wraps the RAGPipeline so the web UI (or any
HTTP client) can use it without knowing any Python details.

Run locally:
    uvicorn edullm_pacer.api.server:app --reload --port 8000

Then point your existing index.html at http://localhost:8000/api/query.
"""
from __future__ import annotations

import os
import time
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from edullm_pacer.chunkers import get_chunker
from edullm_pacer.embeddings import HashEmbedder, SentenceTransformerEmbedder
from edullm_pacer.generation import AnthropicGenerator, DummyGenerator, GroqGenerator, OllamaGenerator, OpenAIGenerator, Generator
from edullm_pacer.pipeline import RAGPipeline
from edullm_pacer.schemas import ChunkingStrategy, Query
from edullm_pacer.utils.logging import get_logger
from edullm_pacer.utils.research_logger import ResearchLogger

logger = get_logger(__name__)


# --------------------------------------------------------------------------
# Global pipeline state
# --------------------------------------------------------------------------


class AppState:
    pipeline: RAGPipeline | None = None
    research_logger: ResearchLogger | None = None
    stats = {
        "total_queries": 0,
        "total_latency_ms": 0.0,
        "startup_time": time.time(),
    }


state = AppState()


def build_default_pipeline(
    chunker_strategy: str = "educational",
    embedder_backend: str = "hash",
    embedder_model: str = "sentence-transformers/all-MiniLM-L6-v2",
    generator: Generator | None = None,
) -> RAGPipeline:
    """Construct a pipeline with sensible defaults."""
    if embedder_backend == "hash":
        embedder = HashEmbedder(dim=128)
    elif embedder_backend == "sentence-transformer":
        embedder = SentenceTransformerEmbedder(model_name=embedder_model)
    else:
        raise ValueError(f"Unknown embedder backend: {embedder_backend}")

    chunker = get_chunker(ChunkingStrategy(chunker_strategy))
    gen = generator or DummyGenerator()
    return RAGPipeline(chunker=chunker, embedder=embedder, generator=gen, top_k=5)


_INDEX_DIR = Path(__file__).parents[4] / "data" / "index"


@asynccontextmanager
async def lifespan(app: FastAPI):  # type: ignore[no-untyped-def]
    """Build the pipeline on startup, clean up on shutdown."""
    logger.info("Starting EduLLM-PACER API server")
    provider = os.getenv("LLM_PROVIDER", "").lower()
    if provider == "ollama":
        generator = OllamaGenerator()
        logger.info(f"Generator: Ollama ({generator.name})")
        state.research_logger = ResearchLogger()
        logger.info(f"Research logger active: {state.research_logger._path}")
    elif os.getenv("OPENAI_API_KEY"):
        generator = OpenAIGenerator()
        logger.info("Generator: OpenAI gpt-4o-mini")
    elif os.getenv("GROQ_API_KEY"):
        generator = GroqGenerator()
        logger.info("Generator: Groq")
    elif os.getenv("ANTHROPIC_API_KEY"):
        generator = AnthropicGenerator()
        logger.info("Generator: Anthropic Claude")
    else:
        generator = DummyGenerator()
        logger.warning("No LLM API key found — using DummyGenerator")
    embedder_model = os.getenv("EDULLM_EMBEDDER_MODEL", "sentence-transformers/all-MiniLM-L6-v2")
    logger.info(f"Embedder: {embedder_model}")
    state.pipeline = build_default_pipeline(
        embedder_backend="sentence-transformer",
        generator=generator,
        embedder_model=embedder_model,
    )

    # Load saved index or build from corpus
    _CORPUS_JSONL = Path(os.getenv("EDULLM_CORPUS_JSONL",
        str(Path(__file__).parents[4] / "data" / "processed" / "documents_reconstructed.jsonl")))

    if (_INDEX_DIR / "meta.json").exists():
        from edullm_pacer.retrieval.faiss_retriever import FaissRetriever
        logger.info(f"Loading saved index from {_INDEX_DIR}")
        state.pipeline.retriever = FaissRetriever.load(_INDEX_DIR, state.pipeline.embedder)
        logger.info(f"Index loaded: {len(state.pipeline):,} chunks ready")
    elif _CORPUS_JSONL.exists():
        from edullm_pacer.schemas import Document
        from edullm_pacer.utils.io import read_jsonl_as
        logger.info(f"Building index from {_CORPUS_JSONL} ...")
        docs = list(read_jsonl_as(_CORPUS_JSONL, Document))
        state.pipeline.index(docs, show_progress=True)
        _INDEX_DIR.mkdir(parents=True, exist_ok=True)
        state.pipeline.retriever.save(_INDEX_DIR)
        logger.info(f"Index built and saved: {len(state.pipeline):,} chunks")
    else:
        logger.warning("No index and no corpus JSONL found — retrieval will return empty results")

    logger.info("Server ready")
    yield
    logger.info("Shutting down")


app = FastAPI(
    title="EduLLM-PACER API",
    version="0.1.0",
    description=(
        "Pedagogy-Aware Adaptive Chunking for Educational RAG. "
        "Research prototype — not for production."
    ),
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # tighten for production
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

from edullm_pacer.api.ollama_routes import router as ollama_router  # noqa: E402
from edullm_pacer.api.task_routes import router as task_router      # noqa: E402
app.include_router(ollama_router)
app.include_router(task_router)

# Mount the bundled web UI so the server is self-contained for demos.
_STATIC_DIR = Path(__file__).parent / "static"
if _STATIC_DIR.exists():
    app.mount("/static", StaticFiles(directory=_STATIC_DIR), name="static")


@app.get("/ui")
def ui() -> FileResponse:
    """Serve the bundled web UI."""
    index = _STATIC_DIR / "index.html"
    if not index.exists():
        raise HTTPException(404, "UI not installed")
    return FileResponse(index)


# --------------------------------------------------------------------------
# Schemas exposed to the UI
# --------------------------------------------------------------------------


class QueryFilters(BaseModel):
    """Mirrors the filter dropdowns in the existing web UI."""

    subject: str | None = None
    grade: str | None = None
    doc_type: str | None = Field(None, alias="resourceType")
    language: str | None = None

    model_config = {"populate_by_name": True}

    def to_metadata_filter(self) -> dict[str, Any]:
        out: dict[str, Any] = {}
        if self.subject:
            out["subject"] = self.subject
        if self.grade and self.grade != "all":
            out["grade"] = self.grade
        if self.doc_type and self.doc_type != "all":
            out["doc_type"] = self.doc_type
        return out


class QueryRequest(BaseModel):
    query: str
    filters: QueryFilters | None = None
    k: int = 5
    language: str = "en"   # "en", "hi", or "bilingual"


class CitedSource(BaseModel):
    source_index: int
    chunk_id: str
    subject: str | None = None
    grade: str | None = None
    doc_type: str | None = None
    preview: str


class QueryResponse(BaseModel):
    answer: str
    sources: list[CitedSource]
    model_name: str | None = None
    retrieval_latency_ms: float | None = None
    generation_latency_ms: float | None = None
    total_latency_ms: float


class StatsResponse(BaseModel):
    total_queries: int
    avg_latency_ms: float
    documents_indexed: int
    chunks_indexed: int
    uptime_seconds: float


# --------------------------------------------------------------------------
# Endpoints
# --------------------------------------------------------------------------


@app.get("/")
@app.get("/health")
def root() -> dict[str, str]:
    return {"status": "ok", "service": "edullm-pacer", "version": "0.1.0"}


@app.get("/api/stats", response_model=StatsResponse)
def stats() -> StatsResponse:
    if state.pipeline is None:
        raise HTTPException(503, "Pipeline not initialized")
    n = state.stats["total_queries"]
    avg = (state.stats["total_latency_ms"] / n) if n else 0.0
    return StatsResponse(
        total_queries=n,
        avg_latency_ms=avg,
        documents_indexed=len({c.metadata.doc_id for c in state.pipeline.retriever._chunks}),
        chunks_indexed=len(state.pipeline),
        uptime_seconds=time.time() - state.stats["startup_time"],
    )


@app.get("/api/chunkers")
def chunkers() -> dict[str, list[str]]:
    from edullm_pacer.chunkers import available_strategies
    return {"strategies": [s.value for s in available_strategies()]}


@app.get("/api/benchmark-stats")
def benchmark_stats() -> dict:
    """Distribution of the 798-query PACER benchmark by subject, grade, and Bloom level."""
    import json
    from collections import Counter

    qs_path = Path(__file__).parents[4] / "data" / "benchmark" / "queries.jsonl"
    if not qs_path.exists():
        raise HTTPException(404, "Benchmark queries file not found")
    queries = [json.loads(l) for l in qs_path.read_text().splitlines() if l.strip()]
    subjects = Counter(q.get("subject", "unknown") for q in queries)
    grades   = Counter(q.get("grade",   "unknown") for q in queries)
    bloom    = Counter(q.get("bloom_level", "unknown") for q in queries)
    return {
        "total":    len(queries),
        "subjects": dict(subjects),
        "grades":   dict(grades),
        "bloom":    dict(bloom),
    }


@app.get("/api/results/{table}")
def get_results(table: str) -> dict:
    """Serve experiment result files from experiments/results/.

    table: one of main, ablation, latency, doctype, kappa, summary
    """
    _RESULTS_DIR = Path(__file__).parents[4] / "experiments" / "results_paper"
    table_map = {
        "main":     _RESULTS_DIR / "table1_main_results.csv",
        "ablation": _RESULTS_DIR / "table2_bge_large_only.csv",
        "kappa":    _RESULTS_DIR / "table3_cas_kappa.json",
        "latency":  _RESULTS_DIR / "table4_latency.csv",
    }
    if table not in table_map:
        raise HTTPException(404, f"Unknown table '{table}'. Choose from: {list(table_map)}")
    path = table_map[table]
    if not path.exists():
        raise HTTPException(404, f"Results file not found: {path.name}. Run experiments first.")
    if path.suffix == ".json":
        import json as _json
        return _json.loads(path.read_text())
    # CSV → list of dicts
    import csv as _csv
    rows = []
    with open(path, newline="") as f:
        for row in _csv.DictReader(f):
            parsed: dict = {}
            for k, v in row.items():
                try:
                    parsed[k] = float(v)
                except (ValueError, TypeError):
                    parsed[k] = v
            rows.append(parsed)
    return {"table": table, "rows": rows}


@app.post("/api/query", response_model=QueryResponse)
def query_endpoint(req: QueryRequest) -> QueryResponse:
    if state.pipeline is None:
        raise HTTPException(503, "Pipeline not initialized")

    _LANG_INSTRUCTION = {
        "hi": "Respond entirely in Hindi (हिंदी में उत्तर दें).",
        "bilingual": "Respond in both English and Hindi side by side.",
    }
    query_text = req.query
    if req.language in _LANG_INSTRUCTION:
        query_text = f"{_LANG_INSTRUCTION[req.language]}\n\n{req.query}"

    q = Query(query_id=f"q_{state.stats['total_queries']}", text=query_text)
    metadata_filter = req.filters.to_metadata_filter() if req.filters else None

    # Thinking models (e.g. gemma4) need substantial headroom beyond the
    # answer tokens; 2048 covers the thinking trace + a full answer.
    # Use the generator's own configured temperature for reproducibility.
    if isinstance(state.pipeline.generator, OllamaGenerator):
        max_tokens   = 2048
        temperature  = state.pipeline.generator._temperature
    else:
        max_tokens   = 512
        temperature  = 0.2

    try:
        result = state.pipeline.ask(q, k=req.k, metadata_filter=metadata_filter,
                                    max_tokens=max_tokens, temperature=temperature)
    except Exception as exc:  # noqa: BLE001
        logger.exception("Query failed")
        raise HTTPException(500, f"Query failed: {exc}") from exc

    # Update stats.
    state.stats["total_queries"] += 1
    state.stats["total_latency_ms"] += result.total_latency_ms

    # Research logging (Ollama runs only — extra is empty for cloud generators).
    if state.research_logger is not None:
        gen_extra = result.generation.extra
        try:
            state.research_logger.log(
                question_id=q.query_id,
                question=req.query,
                model_tag=result.generation.model_name,
                embedding_model=state.pipeline.embedder.name,
                chunk_ids=[r.chunk.chunk_id for r in result.retrieval.retrieved],
                answer=result.generation.answer,
                latency_ms=result.generation.latency_ms,
                prompt_tokens=result.generation.token_usage.get("prompt"),
                completion_tokens=result.generation.token_usage.get("completion"),
                model_digest=gen_extra.get("model_digest"),
                num_ctx=gen_extra.get("num_ctx"),
                temperature=gen_extra.get("temperature"),
                seed=gen_extra.get("seed"),
            )
        except Exception as log_exc:
            logger.warning(f"Research logger failed (non-fatal): {log_exc}")

    sources = []
    for i, r in enumerate(result.retrieval.retrieved, start=1):
        meta = r.chunk.metadata
        sources.append(
            CitedSource(
                source_index=i,
                chunk_id=r.chunk.chunk_id,
                subject=meta.subject,
                grade=meta.grade if isinstance(meta.grade, str) else getattr(meta.grade, "value", None),
                doc_type=meta.doc_type if isinstance(meta.doc_type, str) else getattr(meta.doc_type, "value", None),
                preview=r.chunk.text[:200] + ("…" if len(r.chunk.text) > 200 else ""),
            )
        )

    return QueryResponse(
        answer=result.generation.answer,
        sources=sources,
        model_name=result.generation.model_name,
        retrieval_latency_ms=result.retrieval.latency_ms,
        generation_latency_ms=result.generation.latency_ms,
        total_latency_ms=result.total_latency_ms,
    )
