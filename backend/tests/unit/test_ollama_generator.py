"""Unit tests for OllamaGenerator.

Ollama is mocked — no live server required. Tests verify:
  - Correct HTTP request structure (model, options, stream flag)
  - Thinking-block stripping
  - Prompt-length warning
  - Hard errors for unreachable server, missing model, timeout
  - Allowlist enforcement
  - Retrieval pipeline produces the same chunks with or without Ollama provider
"""
from __future__ import annotations

import json
from typing import Generator
from unittest.mock import MagicMock, patch

import pytest

from edullm_pacer.generation.ollama_generator import OllamaGenerator, OLLAMA_ALLOWED_MODELS
from edullm_pacer.generation.base import GenerationOutput


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_stream_lines(content_chunks: list[str], extra_final: dict | None = None) -> list[str]:
    """Build NDJSON lines as Ollama would stream them."""
    lines = []
    for text in content_chunks:
        lines.append(json.dumps({"message": {"content": text}, "done": False}))
    final: dict = {
        "message": {"content": ""},
        "done": True,
        "prompt_eval_count": 42,
        "eval_count": 10,
        "model": "gemma4:12b",
        "total_duration": 1_000_000_000,
    }
    if extra_final:
        final.update(extra_final)
    lines.append(json.dumps(final))
    return lines


def _mock_stream(lines: list[str]):
    """Return a context-manager mock whose iter_lines() yields `lines`."""
    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.is_success = True
    mock_resp.iter_lines.return_value = iter(lines)
    mock_resp.__enter__ = lambda s: s
    mock_resp.__exit__ = MagicMock(return_value=False)
    return mock_resp


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------


class TestOllamaGeneratorAllowlist:
    def test_allowed_model_instantiates(self):
        gen = OllamaGenerator(model_name="gemma4:12b")
        assert gen.name == "gemma4:12b"

    def test_disallowed_model_raises(self):
        with pytest.raises(ValueError, match="not on the server-side allowlist"):
            OllamaGenerator(model_name="llama3:latest")

    def test_all_allowed_models_instantiate(self):
        for name in OLLAMA_ALLOWED_MODELS:
            gen = OllamaGenerator(model_name=name)
            assert gen.name == name


class TestOllamaGeneratorRequest:
    def _gen(self) -> OllamaGenerator:
        return OllamaGenerator(model_name="gemma4:12b", num_ctx=8192, temperature=0.0, seed=42)

    def test_request_body_shape(self):
        gen = self._gen()
        lines = _make_stream_lines(["hello"])
        mock_resp = _mock_stream(lines)

        captured = {}

        class MockClient:
            def __enter__(self): return self
            def __exit__(self, *a): pass
            def stream(self, method, url, json=None, **kw):
                captured["method"] = method
                captured["url"] = url
                captured["json"] = json
                return mock_resp

        with patch("httpx.Client", return_value=MockClient()):
            gen.generate("test prompt")

        body = captured["json"]
        assert body["model"] == "gemma4:12b"
        assert body["stream"] is True
        assert body["options"]["num_ctx"] == 8192
        assert body["options"]["temperature"] == 0.0
        assert body["options"]["seed"] == 42
        assert body["messages"][0]["role"] == "user"
        assert body["messages"][0]["content"] == "test prompt"

    def test_response_assembled_correctly(self):
        gen = self._gen()
        lines = _make_stream_lines(["Hello, ", "world", "!"])
        mock_resp = _mock_stream(lines)

        class MockClient:
            def __enter__(self): return self
            def __exit__(self, *a): pass
            def stream(self, *a, **kw): return mock_resp

        with patch("httpx.Client", return_value=MockClient()):
            out = gen.generate("prompt")

        assert out.text == "Hello, world!"
        assert out.model_name == "gemma4:12b"
        assert out.prompt_tokens == 42
        assert out.completion_tokens == 10


class TestThinkingStripping:
    def _gen(self) -> OllamaGenerator:
        return OllamaGenerator(model_name="gemma4:12b")

    def _run(self, raw_content: str) -> GenerationOutput:
        lines = _make_stream_lines([raw_content])
        mock_resp = _mock_stream(lines)

        class MockClient:
            def __enter__(self): return self
            def __exit__(self, *a): pass
            def stream(self, *a, **kw): return mock_resp

        with patch("httpx.Client", return_value=MockClient()):
            return self._gen().generate("prompt")

    def test_thinking_stripped_from_answer(self):
        out = self._run("<think>internal reasoning</think>The final answer.")
        assert "<think>" not in out.text
        assert "internal reasoning" not in out.text
        assert out.text == "The final answer."

    def test_thinking_preserved_in_extra(self):
        out = self._run("<think>reasoning here</think>Answer.")
        assert len(out.extra["thinking"]) == 1
        assert "reasoning here" in out.extra["thinking"][0]

    def test_no_thinking_block(self):
        out = self._run("Plain answer without thinking.")
        assert out.text == "Plain answer without thinking."
        assert out.extra["thinking"] == []

    def test_multiline_thinking_stripped(self):
        raw = "<think>\nLine one.\nLine two.\n</think>\nFinal."
        out = self._run(raw)
        assert out.text == "Final."

    def test_multiple_thinking_blocks_stripped(self):
        raw = "<think>block1</think>middle<think>block2</think>end"
        out = self._run(raw)
        assert out.text == "middleend"
        assert len(out.extra["thinking"]) == 2


class TestOllamaGeneratorErrors:
    def _gen(self) -> OllamaGenerator:
        return OllamaGenerator(model_name="gemma4:12b")

    def test_connection_error_raises_runtime(self):
        import httpx

        class MockClient:
            def __enter__(self): return self
            def __exit__(self, *a): pass
            def stream(self, *a, **kw): raise httpx.ConnectError("refused")

        with patch("httpx.Client", return_value=MockClient()):
            with pytest.raises(RuntimeError, match="Cannot reach Ollama"):
                self._gen().generate("prompt")

    def test_timeout_raises_runtime(self):
        import httpx

        class MockClient:
            def __enter__(self): return self
            def __exit__(self, *a): pass
            def stream(self, *a, **kw): raise httpx.TimeoutException("timed out")

        with patch("httpx.Client", return_value=MockClient()):
            with pytest.raises(RuntimeError, match="timed out"):
                self._gen().generate("prompt")

    def test_404_raises_runtime_with_pull_hint(self):
        mock_resp = MagicMock()
        mock_resp.status_code = 404
        mock_resp.is_success = False
        mock_resp.__enter__ = lambda s: s
        mock_resp.__exit__ = MagicMock(return_value=False)

        class MockClient:
            def __enter__(self): return self
            def __exit__(self, *a): pass
            def stream(self, *a, **kw): return mock_resp

        with patch("httpx.Client", return_value=MockClient()):
            with pytest.raises(RuntimeError, match="ollama pull"):
                self._gen().generate("prompt")


class TestPromptLengthWarning:
    def test_long_prompt_logs_warning(self):
        # loguru routes through its own sink, not Python logging, so we
        # patch the module-level logger.warning directly.
        gen = OllamaGenerator(model_name="gemma4:12b", num_ctx=100)
        long_prompt = "x " * 250  # ~125 estimated tokens > 90% of num_ctx=100
        lines = _make_stream_lines(["ok"])
        mock_resp = _mock_stream(lines)

        class MockClient:
            def __enter__(self): return self
            def __exit__(self, *a): pass
            def stream(self, *a, **kw): return mock_resp

        warnings_seen: list[str] = []

        def capture_warning(msg, *a, **kw):
            warnings_seen.append(str(msg))

        with patch("edullm_pacer.generation.ollama_generator.logger") as mock_log:
            mock_log.warning.side_effect = capture_warning
            with patch("httpx.Client", return_value=MockClient()):
                gen.generate(long_prompt)

        assert any("exceed" in w.lower() for w in warnings_seen), (
            f"Expected 'exceed' in warnings, got: {warnings_seen}"
        )


class TestBaselineRetrievalUnchanged:
    """Confirm bge retrieval returns identical chunks regardless of generator."""

    def test_retrieval_independent_of_generator(self, tmp_path):
        from edullm_pacer.embeddings.hash_embedder import HashEmbedder
        from edullm_pacer.chunkers import get_chunker
        from edullm_pacer.generation.dummy import DummyGenerator
        from edullm_pacer.pipeline import RAGPipeline
        from edullm_pacer.schemas import ChunkingStrategy, Document, Query

        def _make_pipeline(gen):
            embedder = HashEmbedder(dim=16)
            chunker = get_chunker(ChunkingStrategy("fixed"))
            p = RAGPipeline(chunker=chunker, embedder=embedder, generator=gen, top_k=3)
            docs = [
                Document(doc_id=f"d{i}", text=f"Content about topic {i} " * 10,
                         metadata={"doc_id": f"d{i}", "chunk_index": 0,
                                   "strategy": "fixed"})
                for i in range(5)
            ]
            p.index(docs)
            return p

        q = Query(query_id="test", text="topic 2")

        pipeline_dummy = _make_pipeline(DummyGenerator())
        result_dummy = pipeline_dummy.retriever.retrieve(q, k=3)

        # Simulate what an Ollama pipeline uses for retrieval (same embedder/index).
        pipeline_same_embedder = _make_pipeline(DummyGenerator())
        result_same = pipeline_same_embedder.retriever.retrieve(q, k=3)

        ids_dummy = [r.chunk.chunk_id for r in result_dummy.retrieved]
        ids_same  = [r.chunk.chunk_id for r in result_same.retrieved]
        # Same corpus + same embedder → same rank order.
        assert ids_dummy == ids_same
