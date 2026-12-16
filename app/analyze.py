import json
import os
from typing import Any

from pydantic import ValidationError

from app.retrieve import retrieve
from app.schemas import Report

MODEL = os.getenv("GROQ_MODEL") or "openai/gpt-oss-120b"
_client = None

QUERIES = [
    "key risk factors",
    "litigation and regulatory exposure",
    "debt liquidity and cash flow",
    "revenue growth drivers and segments",
    "market expansion and strategy",
    "competition and market share",
]

REPORT_SYSTEM = """You are a senior due diligence analyst.
Use ONLY the provided context. Every finding MUST cite one or more sources, copied exactly
from the bracketed tags in the context (for example: apple_10-K_2024.pdf p.23).
If the evidence is insufficient for a point, leave it out. Do not invent numbers.
Severity must be one of: High, Medium, Low.
Return ONLY valid JSON with this schema:
{"company": str, "executive_summary": str,
 "risks": [{"title": str, "severity": str, "explanation": str, "sources": [str]}],
 "growth_opportunities": [{"title": str, "severity": str, "explanation": str, "sources": [str]}]}"""

ASK_SYSTEM = """You are a due diligence analyst. Answer ONLY from the provided context.
Cite sources inline exactly as given in brackets, e.g. [apple_10-K_2024.pdf p.23].
If the context does not contain the answer, say "Insufficient evidence in the provided documents."
Be concise and precise."""


def get_llm():
    """Lazily create the Groq client."""
    global _client
    if _client is None:
        from groq import Groq

        api_key = os.getenv("GROQ_API_KEY")
        if not api_key:
            raise RuntimeError("GROQ_API_KEY is missing. Add it to the .env file and restart the API.")
        _client = Groq(api_key=api_key, timeout=90.0, max_retries=4)
    return _client


def chat(system: str, user: str, json_mode: bool = False) -> str:
    kwargs: dict[str, Any] = {"response_format": {"type": "json_object"}} if json_mode else {}
    out = get_llm().chat.completions.create(
        model=MODEL,
        temperature=0.1,
        messages=[
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ],
        **kwargs,
    )
    return out.choices[0].message.content or ""


def _clean_source(source: str) -> str:
    return source.strip().strip("[]").strip()


def analyze(company: str, per_query: int = 4) -> Report:
    """Generate a structured, source-backed due diligence report."""
    seen: set[str] = set()
    context_blocks: list[str] = []
    valid_sources: set[str] = set()

    for q in QUERIES:
        # Hybrid mode is faster than reranking for multi-query report generation.
        results = retrieve(f"{company} {q}", company, k=per_query, mode="hybrid")
        for item in results:
            text = item["text"].strip()
            if not text or text in seen:
                continue
            seen.add(text)
            source = item["source"]
            valid_sources.add(source)
            context_blocks.append(f"[{source}] {text}")

    if not context_blocks:
        raise ValueError(f"No documents found for '{company}'. Ingest filings first.")

    user_prompt = f"Company: {company}\n\nContext:\n" + "\n\n".join(context_blocks)
    last_err: Exception | None = None

    for _ in range(2):
        try:
            data = json.loads(chat(REPORT_SYSTEM, user_prompt, json_mode=True))
            data["company"] = company
            report = Report(**data)

            # Citation guard: keep only sources that came from retrieved chunks.
            for field in ("risks", "growth_opportunities"):
                kept = []
                for finding in getattr(report, field):
                    finding.sources = [s for s in map(_clean_source, finding.sources) if s in valid_sources]
                    if finding.sources:
                        kept.append(finding)
                setattr(report, field, kept)

            return report
        except (json.JSONDecodeError, ValidationError) as e:
            last_err = e

    raise RuntimeError(f"LLM returned invalid output: {last_err}")


def ask(question: str, company: str, k: int = 6) -> dict:
    """Answer a question using retrieved context only."""
    results = retrieve(question, company, k=k, mode="hybrid_rerank")
    if not results:
        raise ValueError(f"No documents found for '{company}'. Ingest filings first.")

    context = "\n\n".join(f"[{r['source']}] {r['text']}" for r in results)
    answer = chat(ASK_SYSTEM, f"Context:\n{context}\n\nQuestion: {question}")
    return {
        "answer": answer.strip(),
        "sources": sorted({r["source"] for r in results}),
        "contexts": [r["text"] for r in results],
    }
