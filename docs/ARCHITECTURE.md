# Architecture

```mermaid
flowchart LR
    UI[React UI<br/>React Flow subgraph] -- POST /api/preauth/stream (SSE) --> API
    C[Client / curl] -- POST /api/preauth (JSON) --> API
    API[FastAPI<br/>Pydantic schemas] --> AG

    subgraph AG[LangGraph agent]
      direction LR
      I[intake] -->|procedure found| X[extract_facts]
      I -->|unresolved| RP[request_procedure]
      X --> R[retrieve_policy] --> E[evaluate_rules] --> D[decide] --> EX[explain] --> V[verify]
      RP --> EX
      V -->|LLM answer failed guardrail| EX
      V --> F[finalize]
    end

    AG <-- tools --> T[Deterministic tools<br/>lookup_member · resolve_procedure<br/>extract_facts_regex · evaluate_rule]
    T <--> KB[(Policy knowledge base<br/>rules · procedures · plans · members<br/>typed graph + BM25)]
    X -. optional .-> LLM[Groq / Gemini]
    EX -. optional .-> LLM
```

## Components

| Layer | File | Responsibility |
|---|---|---|
| API | `backend/app/main.py` | `POST /api/preauth` (structured JSON), `POST /api/preauth/stream` (SSE), `/api/schema`, `/api/policy/*`, `/api/cases`, serves the built UI |
| Schemas | `backend/app/schemas.py` | Pydantic request and `PreauthDecision` output; JSON Schema at `/api/schema` |
| Agent | `backend/app/agent/graph.py` | LangGraph `StateGraph` with 9 nodes and 2 conditional edges |
| Tools | `backend/app/agent/tools.py` | Member lookup, procedure resolution, fact extraction, 14 criterion checkers, decision aggregation |
| Guardrails | `backend/app/agent/guardrails.py` | Fact grounding, citation grounding, decision consistency, answer grounding |
| LLM | `backend/app/agent/llm.py` | Optional Groq/Gemini JSON calls over HTTP; offline fallback |
| Knowledge | `backend/app/knowledge/store.py` + `data/*.json` | Rule store, typed graph, BM25 retrieval |
| UI | `frontend/src/*` | Case picker, live trace, streamed answer, citations, insights, React Flow subgraph |
| Eval | `evaluation/` | 14 cases, runner, results |

## Agent steps

1. **intake**: tool calls `lookup_member` and `resolve_procedure` (exact code, else BM25 with a confidence margin). Unresolved → `request_procedure`.
2. **extract_facts**: regex extractor always; LLM extractor if a key is set. LLM facts are kept only if their evidence span is verbatim in the notes and the value appears in the span. Explicit request fields win.
3. **retrieve_policy**: graph traversal `proc:<code> -governed_by-> rule:*` plus universal rules (eligibility, network, plan exclusions, appeals).
4. **evaluate_rules**: one `evaluate_rule` tool call per rule, returning `MET / NOT_MET / MISSING_INFO / NOT_APPLICABLE` with the evidence used.
5. **decide**: deterministic aggregation (DENY > REQUEST_INFO > APPROVE).
6. **explain**: builds citations (verbatim rule text), reasoning, related insights from neighbouring graph nodes (alternatives, plan exclusions, documents shared by other rules, appeal and resubmission windows), the decision subgraph, and the answer (template or LLM).
7. **verify**: guardrails. If an LLM-written answer fails, the graph loops back to `explain` once with the grounded template.
8. **finalize**: assembles the `PreauthDecision`.

## Knowledge graph

Node types: `plan`, `procedure`, `rule`, `diagnosis`, `document` (plus `member` and `decision` in the per-request subgraph).
Edge types: `governed_by`, `alternative`, `excludes`, `covers_dx`, `requires_doc`, `references`, and in the subgraph `requests`, `enrolled_in`, `submitted_for`, `drives`.

The per-request subgraph returned in `subgraph` is what the UI draws: rule nodes are coloured by outcome, `drives` edges show which rules determined the decision, and dashed nodes are neighbouring procedures (related insights).

## Mapping to the deliverables

| Deliverable | Where |
|---|---|
| Direct answer | `answer` + `decision` |
| Citations / source nodes | `citations[]` (rule id, section, verbatim quote, status) |
| Related insights / neighbouring nodes | `related_insights[]` with the `node_ids` they come from |
| Subgraph visualisation | `subgraph` + React Flow view |
| Streaming | `POST /api/preauth/stream`: `step`, `tool_call`, `token`, `decision` events |
| Structured output | Pydantic `PreauthDecision`, JSON Schema at `/api/schema` |
| Guardrails | `guardrails` block on every response |
| Evaluation | `evaluation/results.md`, `pytest` |

## Production notes (out of scope here)

Swap the JSON store for a versioned policy DB and the BM25 index for a vector store with the same interface; add a clinician-review queue for medical-necessity denials; persist the trace for audit; authenticate the API and redact PHI in logs.
