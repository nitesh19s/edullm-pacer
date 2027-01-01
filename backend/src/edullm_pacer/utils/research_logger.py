"""Research generation logger.

Appends one JSONL record per generation to data/research_log.jsonl.
Each record captures everything needed to reproduce and audit a run.

Fields logged: timestamp, question_id, model_tag, model_digest,
quantization, ollama_version, num_ctx, temperature, seed,
embedding_model, retrieved chunk_ids, latency_ms, token counts, answer.

Personal data policy: question text is logged (it is NCERT curriculum
content, not student-identifying). Never log student names, IDs, or
other personal identifiers.
"""
from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Any

_DEFAULT_LOG = Path("data") / "research_log.jsonl"


def _ollama_version() -> str | None:
    """Return the running Ollama version string, or None if unavailable."""
    try:
        import httpx
        base = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434").rstrip("/")
        resp = httpx.get(f"{base}/api/version", timeout=3)
        if resp.is_success:
            return resp.json().get("version")
    except Exception:
        pass
    return None


class ResearchLogger:
    """Append-only JSONL logger for generation runs.

    Args:
        log_path: Path to the JSONL file. Created if absent.
    """

    def __init__(self, log_path: Path | str | None = None) -> None:
        self._path = Path(log_path or _DEFAULT_LOG)
        self._path.parent.mkdir(parents=True, exist_ok=True)
        self._ollama_ver: str | None = None  # cached lazily

    def _get_ollama_version(self) -> str | None:
        if self._ollama_ver is None:
            self._ollama_ver = _ollama_version()
        return self._ollama_ver

    def log(
        self,
        *,
        question_id: str,
        question: str,
        model_tag: str,
        embedding_model: str,
        chunk_ids: list[str],
        answer: str,
        latency_ms: float | None = None,
        prompt_tokens: int | None = None,
        completion_tokens: int | None = None,
        # Ollama-specific — None when not using Ollama
        model_digest: str | None = None,
        quantization: str | None = None,
        num_ctx: int | None = None,
        temperature: float | None = None,
        seed: int | None = None,
        # Task-specific (Master Spec v1)
        prompt_version: str | None = None,
        task: str | None = None,
        check_results: dict[str, Any] | None = None,
        extra: dict[str, Any] | None = None,
    ) -> None:
        record: dict[str, Any] = {
            "timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "question_id": question_id,
            "question": question,
            "model_tag": model_tag,
            "model_digest": model_digest,
            "quantization": quantization,
            "ollama_version": self._get_ollama_version() if model_digest else None,
            "num_ctx": num_ctx,
            "temperature": temperature,
            "seed": seed,
            "embedding_model": embedding_model,
            "chunk_ids": chunk_ids,
            "latency_ms": latency_ms,
            "prompt_tokens": prompt_tokens,
            "completion_tokens": completion_tokens,
            "answer": answer,
            "prompt_version": prompt_version,
            "task": task,
            "check_results": check_results,
        }
        if extra:
            record["extra"] = extra

        with self._path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(record, ensure_ascii=False) + "\n")
