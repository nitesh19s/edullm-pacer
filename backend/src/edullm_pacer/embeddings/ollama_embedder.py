"""Ollama embedding backend.

Calls Ollama's /api/embed endpoint. Builds a SEPARATE FAISS index —
never the bge-large-en-v1.5 baseline index. The model name and dimension
are stored in meta.json alongside the index; a mismatched pair is caught
at load time, not at search time.

Configurable query/document prefixes: some models (e.g. nomic-embed-text,
embeddinggemma-2) perform better when queries and documents are prefixed
differently. Defaults are empty strings for maximum compatibility; set
OLLAMA_EMBED_QUERY_PREFIX / OLLAMA_EMBED_DOC_PREFIX in .env to tune.
"""
from __future__ import annotations

import os

import numpy as np

from edullm_pacer.embeddings.base import Embedder, register_embedder
from edullm_pacer.utils.logging import get_logger

logger = get_logger(__name__)


@register_embedder("ollama")
class OllamaEmbedder(Embedder):
    """Embedder backed by Ollama's /api/embed endpoint.

    Args:
        model_name:    Ollama model tag (default: $OLLAMA_EMBED_MODEL).
        base_url:      Ollama server URL (default: $OLLAMA_BASE_URL).
        query_prefix:  Prefix for query strings during retrieval.
        doc_prefix:    Prefix for document strings during indexing.
    """

    def __init__(
        self,
        model_name: str | None = None,
        base_url: str | None = None,
        query_prefix: str | None = None,
        doc_prefix: str | None = None,
    ) -> None:
        self.name = model_name or os.getenv("OLLAMA_EMBED_MODEL", "embeddinggemma-2:740m")
        self._base_url = (
            base_url or os.getenv("OLLAMA_BASE_URL", "http://localhost:11434")
        ).rstrip("/")
        self._query_prefix = (
            query_prefix
            if query_prefix is not None
            else os.getenv("OLLAMA_EMBED_QUERY_PREFIX", "")
        )
        self._doc_prefix = (
            doc_prefix
            if doc_prefix is not None
            else os.getenv("OLLAMA_EMBED_DOC_PREFIX", "")
        )
        self._dim: int | None = None

    @property
    def dim(self) -> int:
        if self._dim is None:
            # Probe with a single string to discover the vector dimension.
            probe = self._embed_raw(["dimension probe"])
            self._dim = probe.shape[1]
            logger.info(f"OllamaEmbedder: model={self.name} dim={self._dim}")
        return self._dim

    # ------------------------------------------------------------------
    # Internal
    # ------------------------------------------------------------------

    def _embed_raw(self, texts: list[str]) -> np.ndarray:
        try:
            import httpx
        except ImportError as exc:
            raise ImportError(
                "OllamaEmbedder requires httpx. Install: pip install httpx"
            ) from exc

        url = f"{self._base_url}/api/embed"
        try:
            resp = httpx.post(
                url,
                json={"model": self.name, "input": texts},
                timeout=120,
            )
        except httpx.ConnectError as exc:
            raise RuntimeError(
                f"Cannot reach Ollama at {self._base_url}. "
                "Start the server with: ollama serve"
            ) from exc

        if resp.status_code == 404:
            raise RuntimeError(
                f"Ollama embedding model '{self.name}' not found. "
                f"Pull it with: ollama pull {self.name}"
            )
        if not resp.is_success:
            raise RuntimeError(
                f"Ollama /api/embed returned HTTP {resp.status_code}: {resp.text}"
            )

        data = resp.json()
        # Ollama returns {"embeddings": [[...], [...], ...]}
        vecs = data.get("embeddings") or data.get("embedding")
        if vecs is None:
            raise RuntimeError(
                f"Unexpected Ollama embed response keys: {list(data.keys())}"
            )
        return np.array(vecs, dtype=np.float32)

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def encode(
        self,
        texts: list[str],
        batch_size: int = 32,
        normalize: bool = True,
        show_progress: bool = False,
        is_query: bool = False,
    ) -> np.ndarray:
        """Encode texts via Ollama.

        Args:
            texts:        Input strings.
            batch_size:   Strings per Ollama call.
            normalize:    L2-normalise output vectors (required for cosine retrieval).
            show_progress: Log progress for large jobs.
            is_query:     If True, prepend query_prefix instead of doc_prefix.
        """
        if not texts:
            return np.zeros((0, self.dim), dtype=np.float32)

        prefix = self._query_prefix if is_query else self._doc_prefix
        prefixed = [prefix + t for t in texts] if prefix else texts

        batches = [prefixed[i: i + batch_size] for i in range(0, len(prefixed), batch_size)]
        all_vecs: list[np.ndarray] = []

        for idx, batch in enumerate(batches):
            if show_progress:
                logger.info(f"OllamaEmbedder: batch {idx + 1}/{len(batches)}")
            all_vecs.append(self._embed_raw(batch))

        result = np.vstack(all_vecs).astype(np.float32)

        if self._dim is None:
            self._dim = result.shape[1]

        if normalize:
            norms = np.linalg.norm(result, axis=1, keepdims=True)
            norms = np.where(norms == 0, 1.0, norms)
            result = result / norms

        return result
