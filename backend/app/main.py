"""FastAPI service for the preauthorization agent."""

from __future__ import annotations

import asyncio
import json
import time
from pathlib import Path
from typing import Any, AsyncIterator

from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles

from .agent import llm
from .agent.graph import AGENT, run_agent
from .knowledge.store import get_kb
from .schemas import PreauthDecision, PreauthRequest

ROOT = Path(__file__).resolve().parents[2]
CASES_FILE = ROOT / "evaluation" / "cases.json"
FRONTEND_DIST = ROOT / "frontend" / "dist"

app = FastAPI(
    title="AI Preauthorization Agent",
    version="1.0.0",
    description="Grounded health-insurance preauthorization agent (synthetic policy). "
    "Returns Approve / Deny / Request Additional Information with citations, related insights and a policy subgraph.",
)
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])


@app.get("/api/health")
def health() -> dict[str, Any]:
    return {"status": "ok", "policy_version": get_kb().version, "llm_provider": llm.provider()}


@app.post("/api/preauth", response_model=PreauthDecision)
async def preauth(req: PreauthRequest) -> PreauthDecision:
    """Run the agent and return the full structured decision."""
    return await run_agent(req)


def _sse(event: str, data: dict[str, Any]) -> str:
    return f"event: {event}\ndata: {json.dumps(data, default=str)}\n\n"


STEP_LABELS = {
    "intake": "Looked up member eligibility and resolved the procedure",
    "extract_facts": "Extracted clinical facts from notes (with evidence spans)",
    "retrieve_policy": "Retrieved governing policy rules from the knowledge graph",
    "evaluate_rules": "Evaluated each rule with deterministic tools",
    "decide": "Aggregated rule outcomes into a decision",
    "request_procedure": "Procedure unresolved: asking for the code instead of guessing",
    "explain": "Built answer, citations, insights and subgraph",
    "verify": "Ran guardrails on citations, decision and answer",
    "finalize": "Assembled structured output",
}


async def _stream(req: PreauthRequest) -> AsyncIterator[str]:
    t0 = time.time()
    trace: list[dict[str, Any]] = []
    final = None
    try:
        async for update in AGENT.astream({"request": req, "trace": []}, stream_mode="updates"):
            for node, delta in update.items():
                delta = delta or {}
                for t in delta.get("trace", []):
                    trace.append(t)
                    if "tool" in t:
                        yield _sse("tool_call", t)
                summary: dict[str, Any] = {"node": node, "label": STEP_LABELS.get(node, node), "elapsed_ms": int((time.time() - t0) * 1000)}
                if "decision" in delta:
                    summary["decision"] = delta["decision"].value
                if "guardrails" in delta:
                    summary["guardrails"] = delta["guardrails"].model_dump()
                yield _sse("step", summary)
                if node == "finalize":
                    final = delta["result"]
                await asyncio.sleep(0)
        if final is None:
            raise RuntimeError("agent finished without a result")
        final.trace = trace
        # Stream the verified answer token by token, then the full structured object.
        for i, word in enumerate(final.answer.split(" ")):
            yield _sse("token", {"text": word if i == 0 else " " + word})
            await asyncio.sleep(0.015)
        yield _sse("decision", final.model_dump(mode="json"))
    except Exception as exc:  # surface errors to the client as an event
        yield _sse("error", {"message": str(exc)})


@app.post("/api/preauth/stream")
async def preauth_stream(req: PreauthRequest) -> StreamingResponse:
    """Server-sent events: `step`, `tool_call`, `token`, then a final `decision` (same schema as /api/preauth)."""
    return StreamingResponse(_stream(req), media_type="text/event-stream", headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@app.get("/api/schema")
def schema() -> dict[str, Any]:
    """JSON Schemas of the request and the structured decision."""
    return {"request": PreauthRequest.model_json_schema(), "decision": PreauthDecision.model_json_schema()}


@app.get("/api/policy")
def policy() -> dict[str, Any]:
    return get_kb().policy


@app.get("/api/policy/rules/{rule_id}")
def rule(rule_id: str) -> dict[str, Any]:
    r = get_kb().get_rule(rule_id)
    if not r:
        raise HTTPException(404, f"rule {rule_id} not in policy")
    return r


@app.get("/api/policy/search")
def search(q: str = Query(..., min_length=2)) -> list[dict[str, Any]]:
    kb = get_kb()
    return [{"code": c, "name": kb.procedures[c]["name"], "score": s} for c, s in kb.search_procedures(q, k=5)]


@app.get("/api/members")
def members() -> list[dict[str, Any]]:
    return list(get_kb().members.values())


@app.get("/api/cases")
def cases() -> list[dict[str, Any]]:
    return json.loads(CASES_FILE.read_text()) if CASES_FILE.exists() else []


if FRONTEND_DIST.exists():
    app.mount("/assets", StaticFiles(directory=FRONTEND_DIST / "assets"), name="assets")

    @app.get("/", include_in_schema=False)
    def index() -> FileResponse:
        return FileResponse(FRONTEND_DIST / "index.html")
