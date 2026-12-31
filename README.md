---
title: EduLLM PACER
colorFrom: blue
colorTo: purple
sdk: docker
pinned: false
license: apache-2.0
short_description: Pedagogy-Aware Chunking for Educational RAG over NCERT content
---

# EduLLM

**Educational Localized Language Model Platform with PACER**

Combined repository for the EduLLM research and demo platform.

## Structure

```
edullm/
├── backend/          # Python research pipeline (PACER)
├── frontend/         # JavaScript web application
├── data/             # NCERT corpus, SQLite DB, benchmarks
├── experiments/      # Reproducible experiment configs + results
├── paper/            # Paper 1 manuscript
└── README.md         # This file
```

## Quick start

```bash
# Backend (cloud generator — needs at least one API key in .env)
cd backend
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev,viz]"
cp ../.env.example ../.env   # then fill in your keys
PYTHONPATH=src pytest tests/ -v
PYTHONPATH=src uvicorn edullm_pacer.api.server:app --port 8000
# Open http://localhost:8000/ui
```

## Local LLM via Ollama (no API key needed)

Runs entirely on your machine. Requires [Ollama](https://ollama.com) installed.

```bash
# 1. Install / verify Ollama
ollama --version           # must be ≥ 0.40

# 2. Pull the research models (~25 GB total)
ollama pull gemma4:12b          # 7.7 GB — main generator
ollama pull gemma4:e4b          # 9.5 GB — low-resource option
ollama pull ornith-1.5:9b       # 6.6 GB — comparison model
ollama pull embeddinggemma-2:740m  # 1.3 GB — multilingual embeddings

# 3. Configure
cp .env.example .env
# In .env set:   LLM_PROVIDER=ollama
#                OLLAMA_MODEL=gemma4:12b

# 4. Start
ollama serve &                           # keep running in background
cd backend
source .venv/bin/activate
LLM_PROVIDER=ollama uvicorn edullm_pacer.api.server:app --app-dir src --port 8000
```

**What changes with Ollama:**
- Generator → `OllamaGenerator` (gemma4:12b by default; allowlist enforced server-side)
- Retrieval → **unchanged** (same bge-large-en-v1.5 FAISS index as the paper baseline)
- Research log → `data/research_log.jsonl` (one JSONL line per query)
- Frontend → "Local model" indicator + model selector in the chat interface

**Ollama-only endpoints:**
- `GET /api/ollama/health` — reachability check
- `GET /api/ollama/models` — installed models on the allowlist

**Multilingual embeddings (opt-in):**
To use `embeddinggemma-2:740m` for Hindi retrieval, set
`EDULLM_EMBEDDER_BACKEND=ollama` and restart. A *separate* index is built in
`data/index_ollama/` — the bge baseline index is never touched.

**Security:** Port 11434 (Ollama) is localhost-only. Never expose it to the network.

## Model comparison script

```bash
# Compare gemma4:12b, gemma4:e4b, ornith-1.5:9b on your question set
python scripts/compare_models.py \
    --questions data/benchmark/sample_questions.csv \
    --output    results/model_comparison.csv
# Resumable: re-run after adding more questions.
# Output has blank faithfulness/grade_fit columns for human raters.
```

## Research

PhD research by Nitesh Sharma, Shoolini University.
Supervisor: Prof. Pankaj Vaidya.
