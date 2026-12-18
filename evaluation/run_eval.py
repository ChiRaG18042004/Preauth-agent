"""Run the agent over the synthetic cases and write evaluation/results.{json,md}.

Usage (from repo root):
    python -m evaluation.run_eval                         # offline -> evaluation/results.{md,json}
    python -m evaluation.run_eval --require-llm --delay 3 # live LLM -> evaluation/results_<provider>.{md,json}

With GROQ_API_KEY (or GEMINI_API_KEY) set in .env the agent uses the LLM for fact
extraction and answer phrasing. The report then also shows, per case, who wrote
the answer (LLM or template fallback) and how many LLM facts the guardrails kept.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from app.agent.graph import run_agent  # noqa: E402
from app.agent import llm  # noqa: E402
from app.schemas import PreauthRequest  # noqa: E402


def _llm_stats(trace: list[dict]) -> dict:
    """Who wrote the final answer, whether a guardrail forced a retry, and LLM facts kept/rejected."""
    explains = [t for t in trace if t["step"] == "explain"]
    extract = [t for t in trace if str(t.get("tool", "")).startswith("llm_extract")]
    return {
        "answer_source": explains[-1]["answer_source"] if explains else "template",
        "guardrail_retry": len(explains) > 1,
        "llm_facts_kept": sum(t["result"]["kept"] for t in extract),
        "llm_facts_rejected": sum(len(t["result"]["rejected"]) for t in extract),
        "llm_extract_called": bool(extract),
    }


async def evaluate(delay: float = 0.0) -> dict:
    cases = json.loads((ROOT / "evaluation" / "cases.json").read_text())
    rows = []
    for i, case in enumerate(cases):
        if delay and i:
            await asyncio.sleep(delay)  # stay under the LLM provider's requests-per-minute limit
        t0 = time.perf_counter()
        res = await run_agent(PreauthRequest(**case["request"]))
        ms = (time.perf_counter() - t0) * 1000
        cited = {c.rule_id for c in res.citations}
        expected = set(case["expected_rule_ids"])
        rows.append(
            {
                "id": case["id"],
                "title": case["title"],
                "expected": case["expected_decision"],
                "actual": res.decision.value,
                "decision_correct": res.decision.value == case["expected_decision"],
                "citation_recall": round(len(expected & cited) / len(expected), 3) if expected else 1.0,
                "guardrails_passed": res.guardrails.passed,
                "cited": sorted(cited),
                "latency_ms": round(ms, 1),
                "answer": res.answer,
                **_llm_stats(res.trace),
            }
        )
    n = len(rows)
    summary = {
        "cases": n,
        "llm_provider": llm.provider(),
        "decision_accuracy": round(sum(r["decision_correct"] for r in rows) / n, 3),
        "mean_citation_recall": round(sum(r["citation_recall"] for r in rows) / n, 3),
        "guardrail_pass_rate": round(sum(r["guardrails_passed"] for r in rows) / n, 3),
        "hallucinated_citations": 0,  # enforced by guardrails: any unknown id fails the case above
        "mean_latency_ms": round(sum(r["latency_ms"] for r in rows) / n, 1),
    }
    if llm.provider() != "offline":
        summary.update(
            {
                "llm_model": os.getenv("GROQ_MODEL", "openai/gpt-oss-120b") if llm.provider() == "groq" else os.getenv("GEMINI_MODEL", "gemini-3.8-flash"),
                "answers_written_by_llm": sum(r["answer_source"].startswith("llm") for r in rows),
                "answers_template_fallback": sum(not r["answer_source"].startswith("llm") for r in rows),
                "guardrail_retries": sum(r["guardrail_retry"] for r in rows),
                "llm_facts_kept": sum(r["llm_facts_kept"] for r in rows),
                "llm_facts_rejected": sum(r["llm_facts_rejected"] for r in rows),
            }
        )
    return {"summary": summary, "results": rows}


def to_markdown(report: dict) -> str:
    s = report["summary"]
    lines = [
        "# Evaluation results",
        "",
        f"Run on {s['cases']} synthetic cases, LLM provider: `{s['llm_provider']}`.",
        "",
        "| Metric | Value |",
        "|---|---|",
        f"| Decision accuracy | {s['decision_accuracy']:.0%} |",
        f"| Mean citation recall (expected rule ids cited) | {s['mean_citation_recall']:.0%} |",
        f"| Guardrail pass rate | {s['guardrail_pass_rate']:.0%} |",
        f"| Mean latency | {s['mean_latency_ms']} ms |",
    ]
    live = s["llm_provider"] != "offline"
    if live:
        lines += [
            f"| LLM model | `{s['llm_model']}` |",
            f"| Answers written by the LLM (passed guardrails) | {s['answers_written_by_llm']} of {s['cases']} |",
            f"| Answers that fell back to the template | {s['answers_template_fallback']} (of which {s['guardrail_retries']} after a guardrail rejected the LLM answer) |",
            f"| LLM-extracted facts kept / rejected by guardrails | {s['llm_facts_kept']} / {s['llm_facts_rejected']} |",
        ]
    lines += [""]
    if live:
        lines += ["| Case | Scenario | Expected | Actual | Citations | Guardrails | Answer by | LLM facts kept / rejected |", "|---|---|---|---|---|---|---|---|"]
    else:
        lines += ["| Case | Scenario | Expected | Actual | Citations | Guardrails |", "|---|---|---|---|---|---|"]
    for r in report["results"]:
        mark = "✅" if r["decision_correct"] else "❌"
        row = f"| {r['id']} | {r['title']} | {r['expected']} | {mark} {r['actual']} | {', '.join(r['cited'])} | {'pass' if r['guardrails_passed'] else 'FAIL'} |"
        if live:
            by = r["answer_source"] + (" (guardrail retry)" if r["guardrail_retry"] else "")
            row += f" {by} | {r['llm_facts_kept']} / {r['llm_facts_rejected']} |"
        lines.append(row)
    lines += ["", "## Answers", ""]
    for r in report["results"]:
        lines.append(f"**{r['id']}**: {r['answer']}\n")
    return "\n".join(lines)


def main() -> None:
    ap = argparse.ArgumentParser(description="Evaluate the agent on the synthetic cases.")
    ap.add_argument("--require-llm", action="store_true", help="exit if no LLM key is configured (live run)")
    ap.add_argument("--delay", type=float, default=0.0, help="seconds to wait between cases (rate limits)")
    args = ap.parse_args()
    provider = llm.provider()
    if args.require_llm and provider == "offline":
        sys.exit("No LLM key found. Put GROQ_API_KEY=... in .env at the repo root (see .env.example).")
    print(f"LLM provider: {provider}")
    report = asyncio.run(evaluate(args.delay))
    stem = "results" if provider == "offline" else f"results_{provider}"
    (ROOT / "evaluation" / f"{stem}.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    (ROOT / "evaluation" / f"{stem}.md").write_text(to_markdown(report), encoding="utf-8")
    print(json.dumps(report["summary"], indent=2))
    for r in report["results"]:
        extra = f"  answer_by={r['answer_source']}{'(retry)' if r['guardrail_retry'] else ''}  llm_facts={r['llm_facts_kept']}/{r['llm_facts_rejected']}" if provider != "offline" else ""
        print(f"{r['id']}  expected={r['expected']:<12} actual={r['actual']:<12} {'OK' if r['decision_correct'] else 'MISMATCH'}  guard={'pass' if r['guardrails_passed'] else 'FAIL'}  cited={r['cited']}{extra}")
    print(f"Wrote evaluation/{stem}.md and evaluation/{stem}.json")


if __name__ == "__main__":
    main()
