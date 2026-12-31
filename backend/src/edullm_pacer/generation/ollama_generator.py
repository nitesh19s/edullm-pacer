"""Ollama local LLM generator.

Calls Ollama's /api/chat endpoint with streaming. Strips <think>…</think>
blocks from the final answer so research participants never see thinking
output; the raw thinking is preserved in GenerationOutput.extra for logging.

Do not fall back to a cloud model on failure — raise explicitly so the
caller knows exactly what went wrong.
"""
from __future__ import annotations

import json
import os
import re
import time
from typing import Any

from edullm_pacer.generation.base import GenerationOutput, Generator, register_generator
from edullm_pacer.utils.logging import get_logger

logger = get_logger(__name__)

_THINK_RE = re.compile(r"<think>.*?</think>", re.DOTALL)

# Server-side allowlist — only these tags may be requested.
OLLAMA_ALLOWED_MODELS: list[str] = [
    "gemma4:12b",
    "gemma4:e4b",
    "ornith-1.5:9b",
]


@register_generator("ollama")
class OllamaGenerator(Generator):
    """Generator backed by a local Ollama server (/api/chat, streaming).

    Args:
        model_name: Ollama model tag. Must be on OLLAMA_ALLOWED_MODELS.
        base_url:   Ollama URL (default: $OLLAMA_BASE_URL or http://localhost:11434).
        num_ctx:    Context window in tokens (default: $OLLAMA_NUM_CTX or 16384).
        temperature: Sampling temperature (default: $OLLAMA_TEMPERATURE or 0).
        seed:       Random seed (default: $OLLAMA_SEED or 42).
        timeout_s:  HTTP timeout in seconds (default: 300).
    """

    def __init__(
        self,
        model_name: str | None = None,
        base_url: str | None = None,
        num_ctx: int | None = None,
        temperature: float | None = None,
        seed: int | None = None,
        timeout_s: int = 300,
    ) -> None:
        self._base_url = (
            base_url or os.getenv("OLLAMA_BASE_URL", "http://localhost:11434")
        ).rstrip("/")
        self.name = model_name or os.getenv("OLLAMA_MODEL", "gemma4:12b")
        self._num_ctx = (
            num_ctx if num_ctx is not None
            else int(os.getenv("OLLAMA_NUM_CTX", "16384"))
        )
        self._temperature = (
            temperature if temperature is not None
            else float(os.getenv("OLLAMA_TEMPERATURE", "0"))
        )
        self._seed = (
            seed if seed is not None
            else int(os.getenv("OLLAMA_SEED", "42"))
        )
        self._timeout_s = timeout_s

        if self.name not in OLLAMA_ALLOWED_MODELS:
            raise ValueError(
                f"Model '{self.name}' is not on the server-side allowlist. "
                f"Allowed: {OLLAMA_ALLOWED_MODELS}"
            )

        logger.info(
            f"OllamaGenerator: model={self.name} num_ctx={self._num_ctx} "
            f"temperature={self._temperature} seed={self._seed}"
        )

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _warn_if_long(self, prompt: str) -> None:
        # Rough estimate: ~4 chars per token.
        estimated = len(prompt) // 4
        threshold = int(self._num_ctx * 0.9)
        if estimated > threshold:
            logger.warning(
                f"Prompt is ~{estimated:,} estimated tokens; this may exceed "
                f"num_ctx={self._num_ctx:,} (90%% threshold={threshold:,}). "
                "Ollama truncates silently."
            )

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def generate(
        self,
        prompt: str,
        max_tokens: int = 512,
        temperature: float | None = None,
        stop: list[str] | None = None,
        format: str | None = None,
    ) -> GenerationOutput:
        try:
            import httpx
        except ImportError as exc:
            raise ImportError(
                "OllamaGenerator requires httpx. Install: pip install httpx"
            ) from exc

        self._warn_if_long(prompt)
        temp = temperature if temperature is not None else self._temperature

        body: dict[str, Any] = {
            "model": self.name,
            "messages": [{"role": "user", "content": prompt}],
            "stream": True,
            "options": {
                "num_ctx": self._num_ctx,
                "temperature": temp,
                "seed": self._seed,
                "num_predict": max_tokens,
            },
        }
        if stop:
            body["options"]["stop"] = stop
        if format:
            body["format"] = format

        url = f"{self._base_url}/api/chat"
        start = time.perf_counter()

        content_parts: list[str] = []
        prompt_tokens: int | None = None
        completion_tokens: int | None = None
        model_digest: str | None = None
        total_duration_ns: int | None = None

        try:
            with httpx.Client(timeout=self._timeout_s) as client:
                with client.stream("POST", url, json=body) as resp:
                    if resp.status_code == 404:
                        raise RuntimeError(
                            f"Ollama model '{self.name}' not found on the server. "
                            f"Pull it with: ollama pull {self.name}"
                        )
                    if not resp.is_success:
                        body_text = resp.read().decode(errors="replace")
                        raise RuntimeError(
                            f"Ollama /api/chat returned HTTP {resp.status_code}: {body_text}"
                        )
                    for line in resp.iter_lines():
                        if not line:
                            continue
                        try:
                            chunk = json.loads(line)
                        except json.JSONDecodeError:
                            continue
                        content = chunk.get("message", {}).get("content", "")
                        if content:
                            content_parts.append(content)
                        if chunk.get("done"):
                            prompt_tokens = chunk.get("prompt_eval_count")
                            completion_tokens = chunk.get("eval_count")
                            model_digest = chunk.get("model")
                            total_duration_ns = chunk.get("total_duration")

        except httpx.ConnectError as exc:
            raise RuntimeError(
                f"Cannot reach Ollama at {self._base_url}. "
                "Start the server with: ollama serve"
            ) from exc
        except httpx.TimeoutException as exc:
            raise RuntimeError(
                f"Ollama request timed out after {self._timeout_s}s. "
                "Try a smaller model or increase OLLAMA_TIMEOUT."
            ) from exc

        elapsed_ms = (time.perf_counter() - start) * 1000.0
        raw_text = "".join(content_parts)

        # Strip thinking blocks — never expose to students.
        thinking_blocks = _THINK_RE.findall(raw_text)
        answer = _THINK_RE.sub("", raw_text).strip()

        if thinking_blocks:
            logger.debug(f"Stripped {len(thinking_blocks)} <think> block(s) from response")

        return GenerationOutput(
            text=answer,
            model_name=self.name,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            latency_ms=elapsed_ms,
            extra={
                "thinking": thinking_blocks,
                "model_digest": model_digest,
                "num_ctx": self._num_ctx,
                "temperature": temp,
                "seed": self._seed,
                "total_duration_ns": total_duration_ns,
            },
        )
