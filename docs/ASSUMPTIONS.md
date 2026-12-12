# Assumptions

The brief asks for the main happy-path flow with clearly stated assumptions. These are the ones this build makes.

## Scope

1. **Synthetic everything.** The policy manual (`backend/app/knowledge/data/policy.json`), members (`members.json`) and cases are invented for the demo. Rule text, thresholds and codes look realistic but are not clinical or insurance guidance.
2. **One payer, two plans.** `Gold PPO` (out-of-network benefits) and `Silver HMO` (no out-of-network benefits, excludes bariatric surgery). One policy version is active (`WHP-PA-2026 v2026.1`).
3. **Happy path only.** No CAPTCHA handling, portal scraping, fax intake, peer-to-peer review, retro-authorisation, concurrent review, appeals workflow or provider notifications. Appeals and resubmission are mentioned as *insights*, not executed.
4. **Single procedure per request.** Multi-line requests would be split upstream.
5. **Eligibility is a lookup.** Member eligibility comes from a local file. A real system would call an eligibility (270/271) service.

## Inputs

6. **Codes are the primary key.** A request should carry a CPT/HCPCS code and ICD-10 codes. If only a description is given, the agent may resolve it through retrieval **only if the match is strong and clearly ahead of the runner-up**; otherwise it returns `REQUEST_INFO` and lists candidates. It never guesses a procedure.
7. **Structured fields beat notes.** Values sent explicitly in `clinical` (e.g. `conservative_therapy_weeks`) take precedence. Facts are extracted from free-text notes only to fill gaps.
8. **Inline notes count as a clinical note.** Non-empty `clinical.notes` satisfies the "at least one clinical note" requirement (GEN-004). Other documents are declared by type in `documents` (e.g. `xray_report`); their content is not parsed.
9. **Months convert to weeks at 4 weeks/month** for conservative-therapy durations.
10. **Negated findings are ignored.** "Denies saddle anesthesia" does not count as a red flag (simple negation window of ~60 characters).
11. **Age** is computed from date of birth on the date of service.

## Decision policy

12. **Three outcomes only**: `APPROVE`, `DENY`, `REQUEST_INFO`.
13. **Precedence**: any failed hard criterion → `DENY`; otherwise any missing item → `REQUEST_INFO`; otherwise `APPROVE`. A definitive failure (e.g. plan exclusion) is not hidden behind a request for more paperwork.
14. **Missing ≠ failed.** Undocumented values (e.g. no BMI) lead to `REQUEST_INFO`, not `DENY`.
15. **Services not on the preauthorization list** are approved administratively, subject to active coverage (GEN-003).
16. **Unknown member id** → `REQUEST_INFO` (cannot verify), not `DENY`. **Lapsed coverage** → `DENY`.
17. **Out-of-network on an HMO** → `DENY` (GEN-002). "Urgent" is not treated as "emergent".
18. **Unknown criterion types fail closed** to `MISSING_INFO` (manual review) instead of passing silently.
19. In production, a `DENY` for medical necessity would go to a clinician reviewer before it is final. Here the agent's `DENY` is a recommendation.

## LLM usage

20. **The LLM never decides.** Rule evaluation and the final decision are deterministic over the knowledge base, so decisions are reproducible and auditable.
21. The LLM (Groq or Gemini, optional) is used for two bounded jobs: extracting facts from notes (each fact must carry a verbatim evidence span), and phrasing the provider-facing answer. Both are checked by guardrails and fall back to deterministic output on any failure.
22. **Offline by default.** With no API key the service runs fully offline with regex extraction and a template answer. The evaluation numbers in `evaluation/results.md` are from offline mode; the LLM path is covered by tests with a mocked LLM (including a hallucinating one), not by live calls.

## Retrieval

23. The policy is small (13 procedures, 30 rules), so a **typed knowledge graph + BM25** index in memory replaces a vector DB. The retrieval interface (`KnowledgeBase.search_procedures`, `rules_for_procedure`) is the seam where Chroma/pgvector would plug in for a real policy manual.
24. **Streaming**: step and tool-call events stream live as LangGraph executes. The answer text is streamed token by token **after** it passes guardrails, so the client never shows unverified text.
