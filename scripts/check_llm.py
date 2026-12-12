"""Live check of the Groq/Gemini path: python scripts/check_llm.py (run from the repo root)."""
import asyncio, json, os, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
from app.agent import llm  # noqa: E402  (loads .env)
from app.agent.graph import run_agent  # noqa: E402
from app.schemas import PreauthRequest  # noqa: E402

print("provider:", llm.provider(), "| model:", os.getenv("GROQ_MODEL") or os.getenv("GEMINI_MODEL") or "default")
if llm.provider() == "offline":
    sys.exit("No API key found. Put GROQ_API_KEY=... in .env at the repo root.")
ping = asyncio.run(llm.complete_json("Reply with JSON.", 'Return {"ok": true}'))
print("raw LLM call:", "OK" if ping else "FAILED (check the key and model id; see the warning above)")
case = json.loads((ROOT / "evaluation" / "cases.json").read_text())[1]
res = asyncio.run(run_agent(PreauthRequest(**case["request"])))
src = [t for t in res.trace if t["step"] == "explain"][-1]["answer_source"]
print(f"{case['id']}: {res.decision.value} (expected {case['expected_decision']}), answer written by: {src}, guardrails passed: {res.guardrails.passed}")
print(res.answer)
