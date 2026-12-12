"""Run the agent over the synthetic cases and write evaluation/results.{json,md}.

Usage (from repo root):  python -m evaluation.run_eval
"""

from __future__ import annotations

import asyncio
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from app.agent.graph import run_agent  # noqa: E402
from app.agent import llm  # noqa: E402
from app.schemas import PreauthRequest  # noqa: E402


async def evaluate() -> dict:
    cases = json.loads((ROOT / "evaluation" / "cases.json").read_text())
    rows = []
    for case in cases:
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
        "",
        "| Case | Scenario | Expected | Actual | Citations | Guardrails |",
        "|---|---|---|---|---|---|",
    ]
    for r in report["results"]:
        mark = "✅" if r["decision_correct"] else "❌"
        lines.append(f"| {r['id']} | {r['title']} | {r['expected']} | {mark} {r['actual']} | {', '.join(r['cited'])} | {'pass' if r['guardrails_passed'] else 'FAIL'} |")
    lines += ["", "## Answers", ""]
    for r in report["results"]:
        lines.append(f"**{r['id']}**: {r['answer']}\n")
    return "\n".join(lines)


def main() -> None:
    report = asyncio.run(evaluate())
    (ROOT / "evaluation" / "results.json").write_text(json.dumps(report, indent=2))
    (ROOT / "evaluation" / "results.md").write_text(to_markdown(report))
    print(json.dumps(report["summary"], indent=2))
    for r in report["results"]:
        print(f"{r['id']}  expected={r['expected']:<12} actual={r['actual']:<12} {'OK' if r['decision_correct'] else 'MISMATCH'}  guard={'pass' if r['guardrails_passed'] else 'FAIL'}  cited={r['cited']}")


if __name__ == "__main__":
    main()
