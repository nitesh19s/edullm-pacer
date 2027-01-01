"""FastAPI router for Ollama integration endpoints.

GET  /api/ollama/health  — reachability check
GET  /api/ollama/models  — installed models filtered to the allowlist

Only models on OLLAMA_ALLOWED_MODELS may be requested. The check is
server-side so the frontend cannot bypass it by crafting its own requests.
"""
from __future__ import annotations

import os

from fastapi import APIRouter, HTTPException

from edullm_pacer.generation.ollama_generator import OLLAMA_ALLOWED_MODELS
from edullm_pacer.utils.logging import get_logger

logger = get_logger(__name__)

router = APIRouter(prefix="/api/ollama", tags=["ollama"])

_EMBED_ALLOWED: list[str] = ["embeddinggemma-2:740m"]


def _ollama_base() -> str:
    return os.getenv("OLLAMA_BASE_URL", "http://localhost:11434").rstrip("/")


def _get_tags() -> dict:
    try:
        import httpx
        resp = httpx.get(f"{_ollama_base()}/api/tags", timeout=5)
        if not resp.is_success:
            raise HTTPException(503, f"Ollama returned HTTP {resp.status_code}")
        return resp.json()
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(
            503,
            f"Ollama not reachable at {_ollama_base()}. "
            "Start it with: ollama serve"
        ) from exc


@router.get("/health")
def ollama_health() -> dict:
    """Return Ollama reachability and the current default model."""
    _get_tags()  # raises 503 if unreachable
    return {
        "status": "ok",
        "url": _ollama_base(),
        "default_model": os.getenv("OLLAMA_MODEL", "gemma4:12b"),
    }


@router.get("/models")
def ollama_models() -> dict:
    """List Ollama models that are both installed and on the allowlist."""
    data = _get_tags()
    installed_names = {m["name"] for m in (data.get("models") or [])}

    gen_available = [m for m in OLLAMA_ALLOWED_MODELS if m in installed_names]
    embed_available = [m for m in _EMBED_ALLOWED if m in installed_names]

    return {
        "generation": {
            "allowed": OLLAMA_ALLOWED_MODELS,
            "installed": gen_available,
        },
        "embedding": {
            "allowed": _EMBED_ALLOWED,
            "installed": embed_available,
        },
    }
