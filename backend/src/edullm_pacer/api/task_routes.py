"""FastAPI router for Master Spec v1 task endpoints.

POST /api/task  — task-aware generation (teach, lesson_plan, questions, feedback)

The existing /api/query endpoint is the research baseline and is NOT touched.
This router adds structured task prompts on top of the same retrieval index.
"""
from __future__ import annotations

import json
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from edullm_pacer.generation.ollama_generator import OllamaGenerator
from edullm_pacer.generation.prompt_builder import VERSION as PROMPT_VERSION
from edullm_pacer.generation.prompt_builder import build_task_prompt
from edullm_pacer.generation.task_checks import run_checks
from edullm_pacer.schemas import Query
from edullm_pacer.utils.logging import get_logger

logger = get_logger(__name__)

router = APIRouter(prefix="/api/task", tags=["task"])


# --------------------------------------------------------------------------
# Request / response schemas
# --------------------------------------------------------------------------


class TaskFilters(BaseModel):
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


class TaskRequest(BaseModel):
    task: str                                   # teach / lesson_plan / questions / feedback
    query: str                                  # student question or topic
    filters: TaskFilters | None = None
    k: int = 5
    language: str = "en"                        # en / hi / bilingual
    chapter: str = ""
    subject: str = ""
    grade: str = ""
    role: str = "an experienced teacher"
    # teach
    style: str = "direct"
    # lesson_plan
    minutes: int = 40
    size: str = "30"
    resources: str = "textbook, blackboard"
    # questions
    n: int = 5
    types: str = "MCQ"
    difficulty: str = "medium"
    # feedback
    student_answer: str = ""
    marks: str = "5"
    rubric: str = ""


class TaskCitedSource(BaseModel):
    source_index: int
    chunk_id: str
    subject: str | None = None
    grade: str | None = None
    doc_type: str | None = None
    preview: str


class TaskResponse(BaseModel):
    task: str
    answer: str
    sources: list[TaskCitedSource]
    model_name: str | None = None
    prompt_version: str
    check_results: dict[str, Any]
    retrieval_latency_ms: float | None = None
    generation_latency_ms: float | None = None
    total_latency_ms: float


# --------------------------------------------------------------------------
# Dependency: get the shared app state
# --------------------------------------------------------------------------


def _get_state():
    from edullm_pacer.api.server import state
    return state


# --------------------------------------------------------------------------
# Endpoint
# --------------------------------------------------------------------------


@router.post("", response_model=TaskResponse)
def task_endpoint(req: TaskRequest, app_state=Depends(_get_state)) -> TaskResponse:
    if app_state.pipeline is None:
        raise HTTPException(503, "Pipeline not initialized")

    if req.task not in ("teach", "lesson_plan", "questions", "feedback"):
        raise HTTPException(400, f"Unknown task '{req.task}'. Use: teach, lesson_plan, questions, feedback")

    import time
    overall_start = time.perf_counter()

    # --- Retrieve ---
    q = Query(query_id=f"task_{req.task}_{int(time.time())}", text=req.query)
    metadata_filter = req.filters.to_metadata_filter() if req.filters else None

    try:
        retrieval = app_state.pipeline.retriever.retrieve(q, k=req.k, metadata_filter=metadata_filter)
    except Exception as exc:
        logger.exception("Retrieval failed")
        raise HTTPException(500, f"Retrieval failed: {exc}") from exc

    retrieval_ms = retrieval.latency_ms
    chunks = [r.chunk for r in retrieval.retrieved]

    # --- Build prompt ---
    prompt = build_task_prompt(
        task=req.task,
        chunks=chunks,
        query=req.query,
        chapter=req.chapter,
        subject=req.subject,
        grade=req.grade,
        role=req.role,
        language=req.language,
        style=req.style,
        minutes=req.minutes,
        size=req.size,
        resources=req.resources,
        n=req.n,
        types=req.types,
        difficulty=req.difficulty,
        student_answer=req.student_answer,
        marks=req.marks,
        rubric=req.rubric,
    )

    # --- Generate ---
    if isinstance(app_state.pipeline.generator, OllamaGenerator):
        max_tokens = 2048
        temperature = app_state.pipeline.generator._temperature
    else:
        max_tokens = 1024 if req.task in ("lesson_plan", "questions") else 512
        temperature = 0.2

    # For questions task, request JSON output format when using Ollama.
    gen_kwargs: dict[str, Any] = {
        "max_tokens": max_tokens,
        "temperature": temperature,
    }
    if req.task == "questions" and isinstance(app_state.pipeline.generator, OllamaGenerator):
        gen_kwargs["format"] = "json"

    import time as _time
    gen_start = _time.perf_counter()
    try:
        gen_out = app_state.pipeline.generator.generate(prompt, **gen_kwargs)
    except Exception as exc:
        logger.exception("Generation failed")
        raise HTTPException(500, f"Generation failed: {exc}") from exc
    generation_ms = (_time.perf_counter() - gen_start) * 1000.0

    answer = gen_out.text

    # --- Run checks ---
    check_results = run_checks(
        task=req.task,
        answer=answer,
        num_chunks=len(chunks),
        target_minutes=req.minutes if req.task == "lesson_plan" else None,
    )

    # Retry once if questions JSON is invalid.
    if req.task == "questions" and not check_results.get("mcq", {}).get("passed", True):
        logger.warning("MCQ check failed on first attempt — retrying with explicit JSON reminder")
        retry_prompt = prompt + "\n\nIMPORTANT: Output ONLY a valid JSON array. No text before or after the array."
        try:
            gen_out = app_state.pipeline.generator.generate(retry_prompt, **gen_kwargs)
            answer = gen_out.text
            check_results = run_checks(task=req.task, answer=answer, num_chunks=len(chunks))
        except Exception:
            pass  # keep original answer and check results

    total_ms = (_time.perf_counter() - overall_start) * 1000.0

    # --- Research logging ---
    if app_state.research_logger is not None:
        try:
            app_state.research_logger.log(
                question_id=q.query_id,
                question=req.query,
                model_tag=gen_out.model_name,
                embedding_model=app_state.pipeline.embedder.name,
                chunk_ids=[c.chunk_id for c in chunks],
                answer=answer,
                latency_ms=gen_out.latency_ms,
                prompt_tokens=gen_out.prompt_tokens,
                completion_tokens=gen_out.completion_tokens,
                model_digest=gen_out.extra.get("model_digest"),
                num_ctx=gen_out.extra.get("num_ctx"),
                temperature=gen_out.extra.get("temperature"),
                seed=gen_out.extra.get("seed"),
                prompt_version=PROMPT_VERSION,
                task=req.task,
                check_results=check_results,
            )
        except Exception as log_exc:
            logger.warning(f"Research logger failed (non-fatal): {log_exc}")

    # --- Build response ---
    sources = []
    for i, chunk in enumerate(chunks, start=1):
        meta = chunk.metadata
        sources.append(TaskCitedSource(
            source_index=i,
            chunk_id=chunk.chunk_id,
            subject=meta.subject,
            grade=meta.grade if isinstance(meta.grade, str) else getattr(meta.grade, "value", None),
            doc_type=meta.doc_type if isinstance(meta.doc_type, str) else getattr(meta.doc_type, "value", None),
            preview=chunk.text[:200] + ("…" if len(chunk.text) > 200 else ""),
        ))

    return TaskResponse(
        task=req.task,
        answer=answer,
        sources=sources,
        model_name=gen_out.model_name,
        prompt_version=PROMPT_VERSION,
        check_results=check_results,
        retrieval_latency_ms=retrieval_ms,
        generation_latency_ms=generation_ms,
        total_latency_ms=total_ms,
    )
