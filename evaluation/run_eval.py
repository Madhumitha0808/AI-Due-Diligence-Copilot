import argparse
import json
import os

from dotenv import load_dotenv

load_dotenv()

from app.retrieve import MODES, retrieve  # noqa: E402


def is_relevant(text: str, keywords, min_match: int) -> bool:
    t = text.lower()
    return sum(1 for k in keywords if k.lower() in t) >= min_match


def eval_retrieval(qa, mode: str, k: int) -> dict:
    hits = 0
    rr_total = 0.0
    precision_total = 0.0

    for item in qa:
        results = retrieve(item["question"], item["company"], k=k, mode=mode)
        flags = [is_relevant(r["text"], item["expected_keywords"], item.get("min_match", 1)) for r in results]
        if any(flags):
            hits += 1
            rr_total += 1.0 / (flags.index(True) + 1)
        precision_total += sum(flags) / max(len(flags), 1)

    n = max(len(qa), 1)
    return {"hit@k": hits / n, "mrr": rr_total / n, "precision@k": precision_total / n}


def eval_faithfulness(qa, k: int):
    """LLM-judged faithfulness: share of answer claims supported by retrieved context."""
    from app.analyze import ask, chat

    judge_system = (
        "You are a strict fact-checker. Split the ANSWER into atomic factual claims and count how many "
        "are directly supported by the CONTEXT. Return ONLY JSON: "
        '{"total_claims": int, "supported_claims": int}'
    )

    scores = []
    for i, item in enumerate(qa, start=1):
        try:
            res = ask(item["question"], item["company"], k=k)
            context = "\n\n".join(res["contexts"])
            raw = chat(judge_system, f"CONTEXT:\n{context}\n\nANSWER:\n{res['answer']}", json_mode=True)
            data = json.loads(raw)
            total = max(int(data.get("total_claims", 0)), 1)
            supported = min(int(data.get("supported_claims", 0)), total)
            score = supported / total
            scores.append(score)
            print(f"  faithfulness {i}/{len(qa)}: {score:.2f}")
        except Exception as e:
            print(f"  faithfulness {i}/{len(qa)}: skipped ({type(e).__name__})")

    if not scores:
        return None, 0
    return sum(scores) / len(scores), len(scores)


def save_results(lines: list[str], out_path: str):
    os.makedirs(os.path.dirname(out_path) or ".", exist_ok=True)
    with open(out_path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")


def main():
    parser = argparse.ArgumentParser(description="Evaluate retrieval and optional faithfulness.")
    parser.add_argument("--qa", default="evaluation/qa_set.json", help="Path to QA JSON file")
    parser.add_argument("--k", type=int, default=5, help="Top-k retrieval depth")
    parser.add_argument("--faithfulness", action="store_true", help="Run LLM-judged faithfulness (requires GROQ_API_KEY)")
    parser.add_argument("--out", default="evaluation/results.md", help="Where to save results markdown")
    args = parser.parse_args()

    with open(args.qa, encoding="utf-8") as f:
        qa = json.load(f)

    rows = []
    for mode in MODES:
        metrics = eval_retrieval(qa, mode, args.k)
        rows.append((mode, metrics))
        print(
            f"{mode:15s} hit@{args.k}={metrics['hit@k']:.2f}  "
            f"MRR={metrics['mrr']:.2f}  P@{args.k}={metrics['precision@k']:.2f}"
        )

    lines = [
        f"Questions: {len(qa)}",
        "",
        f"| Strategy | Hit@{args.k} | MRR | Precision@{args.k} |",
        "|---|---:|---:|---:|",
    ]
    for mode, m in rows:
        lines.append(f"| {mode} | {m['hit@k']:.2f} | {m['mrr']:.2f} | {m['precision@k']:.2f} |")

    save_results(lines, args.out)
    print(f"\nSaved retrieval results to {args.out}")

    if args.faithfulness:
        print("\nRunning faithfulness check (calls Groq)...")
        score, n = eval_faithfulness(qa, args.k)
        if score is None:
            print("Faithfulness could not be computed (check GROQ_API_KEY / connectivity).")
            return
        lines.append("")
        lines.append(f"Faithfulness (LLM-judged, hybrid_rerank): **{score:.2f}** ({n}/{len(qa)} questions scored)")
        save_results(lines, args.out)
        print(f"Faithfulness: {score:.2f} ({n}/{len(qa)} scored)")
        print(f"Updated {args.out}")


if __name__ == "__main__":
    main()
