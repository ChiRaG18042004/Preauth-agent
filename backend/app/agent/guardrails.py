"""Guardrails that keep the agent grounded in the policy knowledge base.

1. Fact grounding: an LLM-extracted fact is kept only if its evidence span is
   verbatim in the notes and (for numbers) the number appears in the span.
2. Citation grounding: every cited rule id must exist in the KB, must have been
   retrieved for this procedure, and its quote must equal the KB text.
3. Decision consistency: the decision must equal the deterministic aggregate of
   the rule checks.
4. Answer grounding: any rule id mentioned in the free-text answer must be one of
   the citations, and the answer must not contradict the decision.
"""

from __future__ import annotations

import re
from typing import Any

from ..knowledge.store import KnowledgeBase
from ..schemas import Citation, DecisionType, ExtractedFact, GuardrailReport, RuleCheck
from .tools import aggregate_decision

RULE_ID = re.compile(r"\b[A-Z]{2,3}(?:-[A-Z]{2,3})?-\d{2,3}\b")
ALLOWED_FIELDS = {
    "conservative_therapy_weeks": int,
    "bmi": float,
    "kl_grade": int,
    "supervised_weight_program_months": int,
    "prior_treatments": list,
    "prior_treatment_months": int,
    "red_flags": list,
    "comorbidities": list,
}


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", s).strip().lower()


def verify_llm_facts(notes: str, raw: list[dict[str, Any]]) -> tuple[list[ExtractedFact], list[str]]:
    kept, rejected = [], []
    n_notes = _norm(notes)
    for item in raw or []:
        field, value, span = item.get("field"), item.get("value"), item.get("evidence_span") or ""
        if field not in ALLOWED_FIELDS:
            rejected.append(f"unknown field '{field}'")
            continue
        if not span or _norm(span) not in n_notes:
            rejected.append(f"{field}: evidence span not found verbatim in notes")
            continue
        typ = ALLOWED_FIELDS[field]
        try:
            if typ is list:
                value = [str(v).lower() for v in (value if isinstance(value, list) else [value])]
            else:
                value = typ(value)
                if field != "conservative_therapy_weeks" and not re.search(rf"\b{re.escape(str(value).rstrip('0').rstrip('.'))}", span):
                    if field == "kl_grade" and re.search(r"\b(I{1,3}|IV)\b", span):
                        pass  # roman numeral grade
                    else:
                        rejected.append(f"{field}: value {value} not present in evidence span")
                        continue
        except (TypeError, ValueError):
            rejected.append(f"{field}: value has wrong type")
            continue
        kept.append(ExtractedFact(field=field, value=value, source="notes_llm", evidence_span=span))
    return kept, rejected


def verify_decision(
    kb: KnowledgeBase,
    decision: DecisionType,
    checks: list[RuleCheck],
    citations: list[Citation],
    retrieved_rule_ids: set[str],
    answer: str,
) -> GuardrailReport:
    passed: list[str] = []
    violations: list[str] = []

    # citation grounding
    for c in citations:
        rule = kb.get_rule(c.rule_id)
        if rule is None:
            violations.append(f"citation {c.rule_id} does not exist in the policy KB")
        elif c.rule_id not in retrieved_rule_ids:
            violations.append(f"citation {c.rule_id} was not retrieved for this procedure")
        elif c.quote != rule["text"]:
            violations.append(f"citation {c.rule_id} quote differs from policy text")
    if citations and not any(v.startswith("citation") for v in violations):
        passed.append(f"{len(citations)} citations resolve to verbatim policy text")
    if not citations and checks:
        violations.append("decision has no citations")

    # every check refers to a real retrieved rule
    unknown = [c.rule_id for c in checks if c.rule_id not in retrieved_rule_ids]
    if unknown:
        violations.append(f"rule checks reference unretrieved rules: {unknown}")
    else:
        passed.append("all rule checks map to retrieved policy rules")

    # decision consistency
    if checks:
        expected = aggregate_decision(checks)
        if expected != decision:
            violations.append(f"decision {decision.value} inconsistent with rule outcomes ({expected.value})")
        else:
            passed.append("decision is consistent with rule outcomes")

    # answer grounding
    cited = {c.rule_id for c in citations}
    mentioned = set(RULE_ID.findall(answer))
    stray = mentioned - cited
    if stray:
        violations.append(f"answer mentions uncited rules: {sorted(stray)}")
    else:
        passed.append("answer mentions only cited rules")
    words = {"APPROVE": r"\bapprov", "DENY": r"\bden(y|ied|ial)", "REQUEST_INFO": r"\b(additional|more|missing) info"}
    if not re.search(words[decision.value], answer, re.I):
        violations.append("answer text does not state the decision")
    else:
        passed.append("answer states the decision")

    return GuardrailReport(passed=not violations, checks=passed, violations=violations)
