# AI Due Diligence Copilot

A local RAG app that analyzes company filings (10-Ks, annual reports, investor decks, etc.) and produces **source-backed** due-diligence insights.

## Features
- PDF ingestion with page-level metadata (and basic table extraction)
- Hybrid retrieval (BM25 + dense embeddings) with Reciprocal Rank Fusion (RRF)
- Optional cross-encoder reranking
- Structured risk/opportunity reports with a citation guard
- Cited Q&A (answers only from retrieved context)
- FastAPI backend + Streamlit UI
- Basic tests + evaluation script

## Setup

```bash
python -m venv .venv
# Linux/macOS:
source .venv/bin/activate
# Windows Git Bash:
# source .venv/Scripts/activate

pip install -r requirements.txt
cp .env.example .env
