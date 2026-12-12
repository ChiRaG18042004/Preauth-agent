# AI Preauthorization Agent

A health-insurance preauthorization agent built with **LangGraph + FastAPI**. It takes a patient and procedure request, checks it against a (synthetic) policy knowledge base, and returns **Approve / Deny / Request Additional Information** with verbatim policy citations, related insights from the policy graph, a decision subgraph, and a guardrail report. Responses are available as a single structured JSON object or as a server-sent-event stream.

![decision view](docs/screenshot.png)

## Highlights

- **Grounded decisions.** Each criterion is checked by a deterministic tool against the policy rules. The LLM never decides, so decisions can be reproduced and audited.
- **Guardrails against invented policy.** Each citation must exist in the knowledge base, must have been retrieved for this procedure, and must quote the rule text verbatim. The decision must match the rule outcomes. LLM-extracted facts need a verbatim evidence span. If an LLM answer cites anything else, the agent replaces it with the grounded template.
- **Knowledge graph.** Plans, procedures, rules, diagnoses and documents are linked. The response includes the subgraph that drove the decision, plus neighbouring nodes such as alternatives that don't need preauthorization, plan exclusions, and other rules that need the same documents.
- **Streaming and structured output.** Agent steps and tool calls stream live over SSE, followed by the verified answer token by token, then the full Pydantic `PreauthDecision`.
- **Runs offline.** No API key is needed. Set `GROQ_API_KEY` or `GEMINI_API_KEY` to turn on LLM fact extraction and answer phrasing.

## Quick start

```bash
# backend
cd backend
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
uvicorn app.main:app --reload --port 8000      # API docs: http://localhost:8000/docs

# frontend (dev, proxies /api to :8000)
cd ../frontend
npm install && npm run dev                      # http://localhost:5173
# or: npm run build  -> FastAPI then serves the UI at http://localhost:8000
```

Docker (API and UI on :8000):

```bash
docker build -t preauth-agent . && docker run -p 8000:8000 preauth-agent
```

### Using Groq (optional)

```bash
cp .env.example .env          # then paste your key after GROQ_API_KEY=
python scripts/check_llm.py   # live check: prints provider, model, decision and who wrote the answer
```

The default model is `openai/gpt-oss-120b`. Groq shut down its Llama models in 2026 ([deprecations](https://console.groq.com/docs/deprecations)). If your Groq console still lists a Llama model, set `GROQ_MODEL` to its exact id. Gemini also works: set `GEMINI_API_KEY` (default `gemini-3.8-flash`). To force offline mode, set `LLM_PROVIDER=offline`.

## API

| Method | Path | Description |
|---|---|---|
| POST | `/api/preauth` | Run the agent, return `PreauthDecision` JSON |
| POST | `/api/preauth/stream` | SSE: `step`, `tool_call`, `token`, then `decision` |
| GET | `/api/schema` | JSON Schemas for request and decision |
| GET | `/api/policy`, `/api/policy/rules/{id}`, `/api/policy/search?q=` | Browse and search the knowledge base |
| GET | `/api/cases`, `/api/members`, `/api/health` | Demo data and status |

Example:

```bash
curl -s localhost:8000/api/preauth -H 'content-type: application/json' -d '{
  "member_id": "M1007", "procedure_code": "72148", "diagnosis_codes": ["M54.50"],
  "date_of_service": "2026-12-20", "provider": {"npi": "1234567890", "in_network": true},
  "clinical": {"notes": "Low back pain 10 days. 2 weeks of NSAIDs. Denies saddle anesthesia."},
  "documents": ["clinical_notes"]
}' | jq '{decision, answer, citations: [.citations[].rule_id]}'
```

```json
{
  "decision": "DENY",
  "answer": "Denied: preauthorization for CPT 72148 (MRI lumbar spine without contrast) ... Only 2 weeks of conservative therapy documented (minimum 6) and no red flag [IMG-LS-02]. The member or provider may appeal within 180 days [GEN-006].",
  "citations": ["IMG-LS-02", "GEN-006"]
}
```

## Evaluation

```bash
python -m evaluation.run_eval     # writes evaluation/results.{md,json}
cd backend && pytest -q           # 30 tests: all cases, guardrails, extraction, API, streaming, hallucinating-LLM fallback
./scripts/demo.sh                 # runs every case against a live server
```

All 14 synthetic cases (approve, deny and request-info across 7 procedure families, eligibility, network, plan exclusion, red-flag waiver, negation and ambiguous input) are decided correctly, with every expected rule cited and every guardrail passing. See [evaluation/results.md](evaluation/results.md).

## Docs

- [Architecture](docs/ARCHITECTURE.md)
- [Assumptions](docs/ASSUMPTIONS.md)
- [Evaluation results](evaluation/results.md)

## Layout

```
backend/app/
  main.py                 FastAPI app
  schemas.py              Pydantic contract
  agent/graph.py          LangGraph workflow
  agent/tools.py          deterministic tools + rule checkers
  agent/guardrails.py     grounding / consistency checks
  agent/llm.py            optional Groq / Gemini client
  knowledge/store.py      rule store, knowledge graph, BM25
  knowledge/data/         synthetic policy + members
backend/tests/            pytest
evaluation/               cases, runner, results
frontend/                 React + React Flow UI
docs/                     architecture, assumptions
```

> All policy content, members and cases are synthetic and for demonstration only.
