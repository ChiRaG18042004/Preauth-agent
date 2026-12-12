"""Deterministic tools the agent calls.

Each tool is a pure function over the request and the knowledge base. The LLM
never decides whether a criterion is met: it can only help *extract* facts from
free-text notes, and those facts must carry a verbatim evidence span.
"""

from __future__ import annotations

import re
from typing import Any, Callable

from ..knowledge.store import KnowledgeBase, member_age
from ..schemas import CheckStatus, DecisionType, ExtractedFact, PreauthRequest, RuleCheck

# --------------------------------------------------------------------------- tool: member lookup


def lookup_member(kb: KnowledgeBase, member_id: str) -> dict[str, Any] | None:
    """Return the member record (eligibility file) or None."""
    return kb.get_member(member_id)


# --------------------------------------------------------------------------- tool: procedure resolution


def resolve_procedure(kb: KnowledgeBase, code: str | None, description: str) -> dict[str, Any]:
    """Resolve the procedure by exact code, else by retrieval over the policy index.

    Retrieval only *suggests* a code; a description-only match is accepted when
    the top hit is strong and clearly ahead of the runner-up, otherwise the agent asks for
    the code (guardrail against guessing).
    """
    proc = kb.get_procedure(code)
    if proc:
        return {"procedure": proc, "method": "code", "candidates": []}
    candidates = kb.search_procedures(description or "", k=3) if description else []
    if candidates:
        top = candidates[0]
        runner = candidates[1][1] if len(candidates) > 1 else 0.0
        if top[1] >= 3.0 and top[1] - runner >= 1.0:
            return {"procedure": kb.procedures[top[0]], "method": "retrieval", "candidates": candidates}
    return {"procedure": None, "method": "unresolved", "candidates": candidates}


# --------------------------------------------------------------------------- tool: fact extraction

_NEG = re.compile(r"\b(no|denies|denied|without|negative for|absence of|ruled out)\b[^.;]{0,40}$", re.I)

_RED_FLAG_TERMS = {
    "progressive neurological deficit": ["progressive neurological deficit", "progressive weakness", "foot drop"],
    "cauda equina": ["cauda equina", "saddle anesthesia", "bladder dysfunction"],
    "malignancy": ["malignancy", "history of cancer", "metastatic"],
    "infection": ["spinal infection", "osteomyelitis", "epidural abscess"],
    "trauma": ["significant trauma", "fall from height", "motor vehicle accident"],
    "acute trauma": ["acute trauma", "acute injury", "twisting injury"],
    "locked knee": ["locked knee", "locking of the knee", "knee locks"],
    "ligament rupture": ["ligament rupture", "acl rupture", "acl tear"],
}

_COMORBIDITY_TERMS = {
    "type 2 diabetes": ["type 2 diabetes", "t2dm", "diabetes mellitus type 2"],
    "hypertension": ["hypertension", "htn"],
    "obstructive sleep apnea": ["obstructive sleep apnea", "osa"],
    "heart failure": ["heart failure", "chf"],
    "copd": ["copd", "chronic obstructive pulmonary"],
    "neuromuscular disease": ["neuromuscular disease", "als", "muscular dystrophy"],
    "opioid use": ["opioid use", "chronic opioid"],
}

_DMARDS = ["methotrexate", "sulfasalazine", "leflunomide", "hydroxychloroquine"]

_ROMAN = {"i": 1, "ii": 2, "iii": 3, "iv": 4}


def _find_terms(notes: str, table: dict[str, list[str]]) -> list[tuple[str, str]]:
    found = []
    low = notes.lower()
    for canonical, synonyms in table.items():
        for syn in synonyms:
            for m in re.finditer(rf"\b{re.escape(syn)}\b", low):
                if _NEG.search(low[max(0, m.start() - 60) : m.start()]):
                    continue  # negated mention ("denies saddle anesthesia")
                found.append((canonical, notes[m.start() : m.end()]))
                break
            else:
                continue
            break
    return found


def extract_facts_regex(notes: str) -> list[ExtractedFact]:
    """Rule-based extraction used offline and as a cross-check for the LLM."""
    facts: list[ExtractedFact] = []
    if not notes:
        return facts

    def add(field: str, value: Any, m: re.Match[str]) -> None:
        facts.append(ExtractedFact(field=field, value=value, source="notes_regex", evidence_span=m.group(0)))

    m = re.search(
        r"(\d+)\s*(weeks?|wks?|months?)\s+(?:of\s+)?(?:[a-z,\- ]{0,40}?)"
        r"(physical therapy|physiotherapy|pt\b|conservative|nsaids?|analgesics|home exercise|activity modification)",
        notes,
        re.I,
    )
    if m:
        n = int(m.group(1))
        weeks = n * 4 if m.group(2).lower().startswith("month") else n
        add("conservative_therapy_weeks", weeks, m)

    m = re.search(r"\bBMI\s*(?:of|is|=|:)?\s*(\d{2}(?:\.\d+)?)", notes, re.I)
    if m:
        add("bmi", float(m.group(1)), m)

    m = re.search(r"(?:Kellgren[- ]Lawrence|\bKL)\s*(?:grade)?\s*(IV|III|II|I|[0-4])\b", notes, re.I)
    if m:
        g = m.group(1).lower()
        add("kl_grade", _ROMAN.get(g, int(g) if g.isdigit() else 0), m)

    m = re.search(r"(\d+)\s*(?:consecutive\s+)?months?\s+(?:of\s+)?(?:a\s+)?(?:medically\s+)?supervised", notes, re.I)
    if m:
        add("supervised_weight_program_months", int(m.group(1)), m)

    for drug in _DMARDS:
        m = re.search(rf"{drug}[^.]{{0,40}}?(\d+)\s*months?|(\d+)\s*months?\s+(?:of\s+)?{drug}", notes, re.I)
        if m:
            facts.append(ExtractedFact(field="prior_treatments", value=[drug], source="notes_regex", evidence_span=m.group(0)))
            months = int(m.group(1) or m.group(2))
            add("prior_treatment_months", months, m)
            break

    for canonical, span in _find_terms(notes, _RED_FLAG_TERMS):
        facts.append(ExtractedFact(field="red_flags", value=[canonical], source="notes_regex", evidence_span=span))
    for canonical, span in _find_terms(notes, _COMORBIDITY_TERMS):
        facts.append(ExtractedFact(field="comorbidities", value=[canonical], source="notes_regex", evidence_span=span))
    return facts


def merge_facts(req: PreauthRequest, extracted: list[ExtractedFact]) -> tuple[dict[str, Any], list[ExtractedFact]]:
    """Explicit request fields win; extracted facts only fill gaps. Returns (facts, used)."""
    c = req.clinical
    facts: dict[str, Any] = c.model_dump(exclude={"notes"})
    used: list[ExtractedFact] = []
    for f in extracted:
        cur = facts.get(f.field)
        if isinstance(cur, list):
            new = [v for v in f.value if v not in cur]
            if new:
                facts[f.field] = cur + new
                used.append(f)
        elif cur is None:
            facts[f.field] = f.value
            used.append(f)
    return facts, used


# --------------------------------------------------------------------------- tool: rule evaluation


def _status(rule: dict[str, Any], status: CheckStatus, detail: str, evidence: list[str] | None = None) -> RuleCheck:
    on_fail = rule.get("criterion", {}).get("on_fail")
    return RuleCheck(
        rule_id=rule["id"],
        title=rule["title"],
        status=status,
        detail=detail,
        evidence=evidence or [],
        on_fail=DecisionType(on_fail) if on_fail else None,
    )


def _match_any(values: list[str], targets: list[str]) -> list[str]:
    vals = [v.lower() for v in values]
    return [t for t in targets if any(t in v or v in t for v in vals)]


Ctx = dict[str, Any]


def _member_active(rule: dict, ctx: Ctx) -> RuleCheck:
    m, dos = ctx["member"], ctx["req"].date_of_service
    if m is None:
        return _status(rule, CheckStatus.MISSING_INFO, f"Member {ctx['req'].member_id} was not found in the eligibility file.")
    ev = [f"coverage {m['coverage_start']} to {m['coverage_end']}", f"date of service {dos}"]
    if m["coverage_start"] <= dos.isoformat() <= m["coverage_end"]:
        return _status(rule, CheckStatus.MET, "Coverage is active on the date of service.", ev)
    return _status(rule, CheckStatus.NOT_MET, "Coverage is not active on the date of service.", ev)


def _network(rule: dict, ctx: Ctx) -> RuleCheck:
    prov, plan = ctx["req"].provider, ctx["plan"]
    if prov.in_network:
        return _status(rule, CheckStatus.MET, "Provider is in network.", [f"NPI {prov.npi} in-network"])
    if plan and plan["out_of_network_covered"]:
        return _status(rule, CheckStatus.MET, f"Out-of-network provider, but {plan['name']} has out-of-network benefits.", [f"NPI {prov.npi} out-of-network"])
    return _status(rule, CheckStatus.NOT_MET, f"Out-of-network provider and {plan['name'] if plan else 'the plan'} has no out-of-network benefits.", [f"NPI {prov.npi} out-of-network"])


def _plan_exclusion(rule: dict, ctx: Ctx) -> RuleCheck:
    plan, code = ctx["plan"], ctx["procedure"]["code"]
    if plan and code in plan.get("excluded_procedures", []):
        return _status(rule, CheckStatus.NOT_MET, f"CPT {code} is excluded under {plan['name']}.", [f"plan {plan['id']}"])
    return _status(rule, CheckStatus.MET, "Service is not a plan exclusion.", [f"plan {plan['id'] if plan else 'unknown'}"])


def _no_preauth(rule: dict, ctx: Ctx) -> RuleCheck:
    return _status(rule, CheckStatus.MET, f"CPT {ctx['procedure']['code']} is not on the preauthorization list.")


def _documents(rule: dict, ctx: Ctx) -> RuleCheck:
    need = rule["criterion"]["documents"]
    have = set(ctx["req"].documents)
    if ctx["req"].clinical.notes.strip():
        have.add("clinical_notes")  # inline notes count as the clinical note
    missing = [d for d in need if d not in have]
    if missing:
        return _status(rule, CheckStatus.MISSING_INFO, f"Missing document(s): {', '.join(missing)}.", [f"attached: {sorted(have) or 'none'}"])
    return _status(rule, CheckStatus.MET, f"Required document(s) present: {', '.join(need)}.", [f"attached: {sorted(have)}"])


def _diagnosis_in(rule: dict, ctx: Ctx) -> RuleCheck:
    codes = rule["criterion"]["codes"]
    dx = ctx["req"].diagnosis_codes
    if not dx:
        return _status(rule, CheckStatus.MISSING_INFO, "No diagnosis code was submitted.")
    hits = [d for d in dx if any(d.startswith(c) for c in codes)]
    if hits:
        return _status(rule, CheckStatus.MET, f"Diagnosis {', '.join(hits)} is a covered indication.", [f"submitted dx {dx}"])
    return _status(rule, CheckStatus.NOT_MET, f"Submitted diagnosis {', '.join(dx)} is not a covered indication (covered: {', '.join(codes)}).", [f"submitted dx {dx}"])


def _conservative(rule: dict, ctx: Ctx) -> RuleCheck:
    crit, f = rule["criterion"], ctx["facts"]
    waived = _match_any(f.get("red_flags", []), crit.get("waived_by_red_flags", []))
    if waived:
        return _status(rule, CheckStatus.MET, f"Conservative-therapy requirement waived: red flag ({', '.join(waived)}).", [f"red flags {f.get('red_flags')}"])
    weeks = f.get("conservative_therapy_weeks")
    if weeks is None:
        return _status(rule, CheckStatus.MISSING_INFO, f"Duration of conservative therapy not documented (need {crit['min_weeks']} weeks).")
    if weeks >= crit["min_weeks"]:
        return _status(rule, CheckStatus.MET, f"{weeks} weeks of conservative therapy documented (minimum {crit['min_weeks']}).", [f"{weeks} weeks"])
    return _status(rule, CheckStatus.NOT_MET, f"Only {weeks} weeks of conservative therapy documented (minimum {crit['min_weeks']}) and no red flag.", [f"{weeks} weeks"])


def _min_value(rule: dict, ctx: Ctx) -> RuleCheck:
    c = rule["criterion"]
    v = ctx["facts"].get(c["field"])
    if v is None:
        return _status(rule, CheckStatus.MISSING_INFO, f"{c['label']} not documented (need at least {c['min']}).")
    if v >= c["min"]:
        return _status(rule, CheckStatus.MET, f"{c['label']} = {v} (minimum {c['min']}).", [f"{c['field']}={v}"])
    return _status(rule, CheckStatus.NOT_MET, f"{c['label']} = {v}, below the minimum of {c['min']}.", [f"{c['field']}={v}"])


def _max_value(rule: dict, ctx: Ctx) -> RuleCheck:
    c = rule["criterion"]
    v = ctx["facts"].get(c["field"])
    if v is None:
        return _status(rule, CheckStatus.MISSING_INFO, f"{c['label']} not documented.")
    if v <= c["max"]:
        return _status(rule, CheckStatus.MET, f"{c['label']} = {v} (must be below {round(c['max'] + 0.01)}).", [f"{c['field']}={v}"])
    return _status(rule, CheckStatus.NOT_MET, f"{c['label']} = {v}, exceeds the limit (must be below {round(c['max'] + 0.01)}).", [f"{c['field']}={v}"])


def _bmi_bariatric(rule: dict, ctx: Ctx) -> RuleCheck:
    c, f = rule["criterion"], ctx["facts"]
    bmi = f.get("bmi")
    if bmi is None:
        return _status(rule, CheckStatus.MISSING_INFO, "BMI not documented.")
    comorb = _match_any(f.get("comorbidities", []), c["comorbidities"])
    ev = [f"bmi={bmi}", f"comorbidities={f.get('comorbidities', [])}"]
    if bmi >= c["bmi_high"]:
        return _status(rule, CheckStatus.MET, f"BMI {bmi} is at or above {c['bmi_high']}.", ev)
    if bmi >= c["bmi_low"] and comorb:
        return _status(rule, CheckStatus.MET, f"BMI {bmi} with qualifying comorbidity ({', '.join(comorb)}).", ev)
    return _status(rule, CheckStatus.NOT_MET, f"BMI {bmi} does not meet the threshold ({c['bmi_high']}, or {c['bmi_low']} with a qualifying comorbidity).", ev)


def _min_age(rule: dict, ctx: Ctx) -> RuleCheck:
    if ctx["member"] is None:
        return _status(rule, CheckStatus.MISSING_INFO, "Age unknown (member not found).")
    age = member_age(ctx["member"], ctx["req"].date_of_service)
    ok = age >= rule["criterion"]["min"]
    return _status(rule, CheckStatus.MET if ok else CheckStatus.NOT_MET, f"Member age {age} (minimum {rule['criterion']['min']}).", [f"age={age}"])


def _prior_or_waiver(rule: dict, ctx: Ctx) -> RuleCheck:
    c, f = rule["criterion"], ctx["facts"]
    if c["prior_document"] in ctx["req"].documents:
        return _status(rule, CheckStatus.MET, f"Prior {c['prior_document'].replace('_', ' ')} submitted.")
    waived = _match_any(f.get("comorbidities", []), c["waivers"])
    if waived:
        return _status(rule, CheckStatus.MET, f"Home testing inappropriate due to {', '.join(waived)}.", [f"comorbidities={f.get('comorbidities')}"])
    return _status(rule, CheckStatus.NOT_MET, "No prior home sleep apnea test and no comorbidity that waives it.", [f"comorbidities={f.get('comorbidities', [])}"])


def _prior_treatment(rule: dict, ctx: Ctx) -> RuleCheck:
    c, f = rule["criterion"], ctx["facts"]
    tried = _match_any(f.get("prior_treatments", []), c["treatments"])
    if not tried:
        if not f.get("prior_treatments"):
            return _status(rule, CheckStatus.MISSING_INFO, "Prior conventional DMARD therapy not documented.")
        return _status(rule, CheckStatus.NOT_MET, f"Prior treatments {f.get('prior_treatments')} do not include a conventional DMARD.")
    months = f.get("prior_treatment_months")
    if months is None:
        return _status(rule, CheckStatus.MISSING_INFO, f"Duration of {', '.join(tried)} not documented (need {c['min_months']} months).")
    if months >= c["min_months"]:
        return _status(rule, CheckStatus.MET, f"{months} months of {', '.join(tried)} with inadequate response.", [f"{tried} {months} months"])
    return _status(rule, CheckStatus.NOT_MET, f"Only {months} months of {', '.join(tried)} (minimum {c['min_months']}).", [f"{tried} {months} months"])


def _informational(rule: dict, ctx: Ctx) -> RuleCheck:
    return _status(rule, CheckStatus.NOT_APPLICABLE, "Informational rule; no criterion to evaluate.")


CHECKS: dict[str, Callable[[dict, Ctx], RuleCheck]] = {
    "member_active": _member_active,
    "network": _network,
    "plan_exclusion": _plan_exclusion,
    "no_preauth_required": _no_preauth,
    "documents_required": _documents,
    "diagnosis_in": _diagnosis_in,
    "conservative_therapy": _conservative,
    "min_value": _min_value,
    "max_value": _max_value,
    "bmi_bariatric": _bmi_bariatric,
    "min_age": _min_age,
    "prior_or_waiver": _prior_or_waiver,
    "prior_treatment": _prior_treatment,
    "informational": _informational,
}


def evaluate_rule(rule: dict[str, Any], ctx: Ctx) -> RuleCheck:
    """Tool: evaluate one policy rule. Unknown criterion types fail closed (manual review)."""
    fn = CHECKS.get(rule.get("criterion", {}).get("type", ""))
    if fn is None:
        return _status(rule, CheckStatus.MISSING_INFO, "Rule has no machine-checkable criterion; needs manual review.")
    return fn(rule, ctx)


def aggregate_decision(checks: list[RuleCheck]) -> DecisionType:
    """DENY if any hard criterion fails; else REQUEST_INFO if anything is missing; else APPROVE."""
    if any(c.status == CheckStatus.NOT_MET and c.on_fail == DecisionType.DENY for c in checks):
        return DecisionType.DENY
    if any(
        c.status == CheckStatus.MISSING_INFO or (c.status == CheckStatus.NOT_MET and c.on_fail == DecisionType.REQUEST_INFO)
        for c in checks
    ):
        return DecisionType.REQUEST_INFO
    return DecisionType.APPROVE
