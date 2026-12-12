"""LangGraph workflow for the preauthorization agent.

    intake ──► extract_facts ──► retrieve_policy ──► evaluate_rules ──► decide ──► explain ──► verify ──► END
       │                                                                              ▲            │
       └──(procedure unresolved)──► request_procedure ─────────────────────────────────┘  (answer fails
                                                                                          guardrail: retry
                                                                                          with template)
"""

from __future__ import annotations

import json
import operator
import time
import uuid
from typing import Annotated, Any, TypedDict

from langgraph.graph import END, START, StateGraph

from ..knowledge.store import KnowledgeBase, get_kb, member_age
from ..schemas import (
    CheckStatus,
    Citation,
    DecisionType,
    ExtractedFact,
    GraphEdge,
    GraphNode,
    GuardrailReport,
    Insight,
    PreauthDecision,
    PreauthRequest,
    RuleCheck,
    Subgraph,
)
from . import llm, tools
from .guardrails import verify_decision, verify_llm_facts


class AgentState(TypedDict, total=False):
    request: PreauthRequest
    request_id: str
    member: dict[str, Any] | None
    plan: dict[str, Any] | None
    procedure: dict[str, Any] | None
    resolution: dict[str, Any]
    extracted: list[ExtractedFact]
    facts: dict[str, Any]
    rules: list[dict[str, Any]]
    checks: list[RuleCheck]
    decision: DecisionType
    citations: list[Citation]
    reasoning: list[str]
    missing: list[str]
    insights: list[Insight]
    subgraph: Subgraph
    answer: str
    answer_source: str
    force_template: bool
    guardrails: GuardrailReport
    result: PreauthDecision
    trace: Annotated[list[dict[str, Any]], operator.add]


def _t(step: str, **kw: Any) -> dict[str, Any]:
    return {"step": step, "ts": round(time.time(), 3), **kw}


# ============================================================================ nodes


def intake(state: AgentState) -> AgentState:
    kb = get_kb()
    req = state["request"]
    member = tools.lookup_member(kb, req.member_id)
    plan = kb.plans.get(member["plan_id"]) if member else None
    res = tools.resolve_procedure(kb, req.procedure_code, req.procedure_description)
    trace = [
        _t("intake", tool="lookup_member", args={"member_id": req.member_id}, result="found" if member else "not found"),
        _t(
            "intake",
            tool="resolve_procedure",
            args={"code": req.procedure_code, "description": req.procedure_description},
            result={"method": res["method"], "code": res["procedure"]["code"] if res["procedure"] else None, "candidates": res["candidates"]},
        ),
    ]
    return {
        "request_id": req.request_id or f"PA-{uuid.uuid4().hex[:8].upper()}",
        "member": member,
        "plan": plan,
        "procedure": res["procedure"],
        "resolution": res,
        "trace": trace,
    }


async def extract_facts(state: AgentState) -> AgentState:
    req = state["request"]
    notes = req.clinical.notes
    extracted = tools.extract_facts_regex(notes)
    trace = [_t("extract_facts", tool="extract_facts_regex", result=[f.model_dump() for f in extracted])]
    if notes and llm.provider() != "offline":
        raw = await llm.complete_json(llm.EXTRACT_SYSTEM, f"Clinical note:\n{notes}")
        if raw is not None:
            kept, rejected = verify_llm_facts(notes, raw.get("facts", []))
            have = {(f.field, json.dumps(f.value)) for f in extracted}
            extracted += [f for f in kept if (f.field, json.dumps(f.value)) not in have and f.field not in {e.field for e in extracted}]
            trace.append(_t("extract_facts", tool=f"llm_extract[{llm.provider()}]", result={"kept": len(kept), "rejected": rejected}))
    facts, used = tools.merge_facts(req, extracted)
    return {"facts": facts, "extracted": used, "trace": trace}


def retrieve_policy(state: AgentState) -> AgentState:
    kb = get_kb()
    proc = state["procedure"]
    rules = kb.rules_for_procedure(proc["code"])
    return {
        "rules": rules,
        "trace": [_t("retrieve_policy", tool="graph_retrieve", args={"node": f"proc:{proc['code']}"}, result=[r["id"] for r in rules])],
    }


def evaluate_rules(state: AgentState) -> AgentState:
    ctx = {
        "req": state["request"],
        "member": state["member"],
        "plan": state["plan"],
        "procedure": state["procedure"],
        "facts": state["facts"],
    }
    checks, trace = [], []
    for rule in state["rules"]:
        chk = tools.evaluate_rule(rule, ctx)
        checks.append(chk)
        if chk.status != CheckStatus.NOT_APPLICABLE:
            trace.append(_t("evaluate_rules", tool="evaluate_rule", args={"rule_id": rule["id"]}, result=chk.status.value, detail=chk.detail))
    return {"checks": checks, "trace": trace}


def decide(state: AgentState) -> AgentState:
    d = tools.aggregate_decision(state["checks"])
    return {"decision": d, "trace": [_t("decide", result=d.value)]}


def request_procedure(state: AgentState) -> AgentState:
    """Procedure could not be identified: never guess, ask for the code."""
    kb = get_kb()
    cands = state["resolution"]["candidates"]
    rule = kb.get_rule("GEN-004")
    return {
        "rules": [rule],
        "checks": [],
        "decision": DecisionType.REQUEST_INFO,
        "missing": ["procedure_code (CPT/HCPCS) - the requested service could not be matched to the policy"],
        "trace": [_t("request_procedure", result="REQUEST_INFO", candidates=cands)],
    }


def _citations(kb: KnowledgeBase, decision: DecisionType, checks: list[RuleCheck], rules: list[dict]) -> list[Citation]:
    if not checks:
        ids = {r["id"]: None for r in rules}
    elif decision == DecisionType.DENY:
        ids = {c.rule_id: c.status for c in checks if c.status == CheckStatus.NOT_MET and c.on_fail == DecisionType.DENY}
        ids["GEN-006"] = None
    elif decision == DecisionType.REQUEST_INFO:
        ids = {c.rule_id: c.status for c in checks if c.status in (CheckStatus.MISSING_INFO, CheckStatus.NOT_MET)}
        if any(r["id"] == "GEN-004" for r in rules):
            ids.setdefault("GEN-004", None)  # 14-day resubmission window
        ids["GEN-006"] = None
    else:
        ids = {c.rule_id: c.status for c in checks if c.status == CheckStatus.MET}
    out = []
    for rid, st in ids.items():
        r = kb.get_rule(rid)
        if r:
            out.append(Citation(rule_id=rid, section=r["section"], title=r["title"], quote=r["text"], status=st))
    return out


def _insights(kb: KnowledgeBase, state: AgentState, decision: DecisionType, checks: list[RuleCheck]) -> list[Insight]:
    out: list[Insight] = []
    proc = state.get("procedure")
    if proc is None:
        for code, score in state["resolution"]["candidates"]:
            p = kb.procedures[code]
            out.append(Insight(kind="info", text=f"Possible match: CPT {code} {p['name']} (retrieval score {score}). Please confirm the code.", node_ids=[f"proc:{code}"]))
        return out
    pid = f"proc:{proc['code']}"
    # alternatives (neighbouring procedure nodes)
    for nb, label in kb.neighbors(pid):
        if label == "alternative":
            alt = kb.procedures[nb.split(":", 1)[1]]
            tag = "does not require preauthorization" if not alt["requires_preauth"] else "requires preauthorization"
            out.append(Insight(kind="alternative", text=f"Alternative: CPT {alt['code']} {alt['name']} {tag}.", node_ids=[pid, nb]))
    # plan exclusion neighbours
    for nb, label in kb.neighbors(pid):
        if label == "~excludes":
            plan = kb.plans[nb.split(":", 1)[1]]
            others = [p["name"] for p in kb.plans.values() if proc["code"] not in p["excluded_procedures"]]
            out.append(Insight(kind="related_rule", text=f"{plan['name']} excludes this service; it is a covered benefit under {', '.join(others)}.", node_ids=[nb, pid, "rule:GEN-005"]))
    # actionable next steps from failed / missing checks
    facts = state.get("facts", {})
    for c in checks:
        rule = kb.get_rule(c.rule_id)
        crit = rule.get("criterion", {})
        if c.status == CheckStatus.NOT_MET and crit.get("type") == "conservative_therapy" and facts.get("conservative_therapy_weeks") is not None:
            gap = crit["min_weeks"] - facts["conservative_therapy_weeks"]
            out.append(Insight(kind="next_step", text=f"Eligible for resubmission after about {gap} more week(s) of documented conservative therapy, or sooner if a red flag develops.", node_ids=[f"rule:{c.rule_id}"]))
        if c.status == CheckStatus.MISSING_INFO and crit.get("type") == "documents_required":
            for d in crit["documents"]:
                users = [n for n, lab in kb.neighbors(f"doc:{d}") if lab == "~requires_doc" and n != f"rule:{c.rule_id}"]
                extra = f" (also required by {', '.join(u.split(':')[1] for u in users)})" if users else ""
                out.append(Insight(kind="next_step", text=f"Attach '{d.replace('_', ' ')}'{extra}.", node_ids=[f"rule:{c.rule_id}", f"doc:{d}"]))
    if decision == DecisionType.DENY:
        out.append(Insight(kind="appeal", text="The member or provider may appeal within 180 days of this decision.", node_ids=["rule:GEN-006"]))
    if decision == DecisionType.REQUEST_INFO:
        out.append(Insight(kind="appeal", text="This is not a denial; resubmit with the missing items within 14 calendar days.", node_ids=["rule:GEN-004", "rule:GEN-006"]))
    return out


def _subgraph(kb: KnowledgeBase, state: AgentState, decision: DecisionType, checks: list[RuleCheck]) -> Subgraph:
    req = state["request"]
    nodes: dict[str, GraphNode] = {}
    edges: list[GraphEdge] = []

    def edge(a: str, b: str, label: str) -> None:
        edges.append(GraphEdge(id=f"{a}->{b}", source=a, target=b, label=label))

    nodes["decision"] = GraphNode(id="decision", label=decision.value.replace("_", " "), type="decision", status=decision)
    mid = f"member:{req.member_id}"
    m = state.get("member")
    nodes[mid] = GraphNode(id=mid, label=f"{req.member_id}{' ' + m['name'] if m else ' (unknown)'}", type="member")
    plan = state.get("plan")
    if plan:
        nodes[f"plan:{plan['id']}"] = GraphNode(id=f"plan:{plan['id']}", label=plan["name"], type="plan")
        edge(mid, f"plan:{plan['id']}", "enrolled_in")
    proc = state.get("procedure")
    if proc is None:
        for code, _ in state["resolution"]["candidates"]:
            nodes[f"proc:{code}"] = GraphNode(id=f"proc:{code}", label=f"{code} {kb.procedures[code]['name']}", type="procedure", data={"candidate": True})
            edge(mid, f"proc:{code}", "candidate")
        nodes["rule:GEN-004"] = GraphNode(id="rule:GEN-004", label="GEN-004 Required supporting documentation", type="rule", status=CheckStatus.MISSING_INFO)
        edge("rule:GEN-004", "decision", "drives")
        return Subgraph(nodes=list(nodes.values()), edges=edges)

    pid = f"proc:{proc['code']}"
    nodes[pid] = GraphNode(id=pid, label=f"{proc['code']} {proc['name']}", type="procedure", data={"requires_preauth": proc["requires_preauth"]})
    edge(mid, pid, "requests")
    if plan and proc["code"] in plan["excluded_procedures"]:
        edge(f"plan:{plan['id']}", pid, "excludes")
    present_docs = set(req.documents) | ({"clinical_notes"} if req.clinical.notes.strip() else set())
    for c in checks:
        if c.status == CheckStatus.NOT_APPLICABLE and c.rule_id != "GEN-006":
            continue
        rid = f"rule:{c.rule_id}"
        r = kb.get_rule(c.rule_id)
        nodes[rid] = GraphNode(id=rid, label=f"{c.rule_id} {c.title}", type="rule", status=c.status, data={"section": r["section"], "text": r["text"], "detail": c.detail})
        edge(pid, rid, "governed_by")
        if c.status in (CheckStatus.NOT_MET, CheckStatus.MISSING_INFO) or (decision == DecisionType.APPROVE and c.status == CheckStatus.MET):
            edge(rid, "decision", "drives")
        crit = r.get("criterion", {})
        if crit.get("type") == "diagnosis_in":
            for dx in req.diagnosis_codes:
                did = f"dx:{dx}"
                nodes[did] = GraphNode(id=did, label=dx, type="diagnosis", status=CheckStatus.MET if any(dx.startswith(x) for x in crit["codes"]) else CheckStatus.NOT_MET)
                edge(did, rid, "submitted_for")
        for d in crit.get("documents", []) + ([crit["prior_document"]] if crit.get("prior_document") else []):
            did = f"doc:{d}"
            nodes[did] = GraphNode(id=did, label=d.replace("_", " "), type="document", status=CheckStatus.MET if d in present_docs else CheckStatus.MISSING_INFO)
            edge(rid, did, "requires_doc")
    for nb, label in kb.neighbors(pid):
        if label in ("alternative", "~references"):
            code = nb.split(":", 1)[1]
            if nb not in nodes:
                nodes[nb] = GraphNode(id=nb, label=f"{code} {kb.procedures[code]['name']}", type="procedure", data={"neighbor": True, "requires_preauth": kb.procedures[code]["requires_preauth"]})
                edge(pid, nb, "alternative")
    return Subgraph(nodes=list(nodes.values()), edges=edges)


def _template_answer(state: AgentState, decision: DecisionType, checks: list[RuleCheck], citations: list[Citation], missing: list[str]) -> str:
    req, proc = state["request"], state.get("procedure")
    what = f"CPT {proc['code']} ({proc['name']})" if proc else "the requested service"
    who = f"member {req.member_id}, date of service {req.date_of_service}"
    if decision == DecisionType.APPROVE:
        if proc and not proc["requires_preauth"]:
            return f"Approved: no preauthorization is required for {what} for {who} [GEN-003]; it is approved administratively because coverage is active [GEN-001]."
        gen = " ".join(f"[{c.rule_id}]" for c in citations if c.rule_id.startswith("GEN"))
        key = "; ".join(f"{c.detail.rstrip('.')} [{c.rule_id}]" for c in checks if c.status == CheckStatus.MET and not c.rule_id.startswith("GEN"))
        return (
            f"Approved: preauthorization for {what} for {who} is approved; all {len(citations)} applicable criteria are met. "
            + (f"Clinical criteria: {key}. " if key else "")
            + f"Eligibility, network, benefit and documentation checks passed {gen}."
        )
    if decision == DecisionType.DENY:
        reasons = "; ".join(f"{c.detail.rstrip('.')} [{c.rule_id}]" for c in checks if c.status == CheckStatus.NOT_MET and c.on_fail == DecisionType.DENY)
        return f"Denied: preauthorization for {what} for {who} is denied. Reason: {reasons}. The member or provider may appeal within 180 days [GEN-006]."
    items = "; ".join(f"{c.detail.rstrip('.')} [{c.rule_id}]" for c in checks if c.status in (CheckStatus.MISSING_INFO, CheckStatus.NOT_MET)) or "; ".join(missing)
    tail = " Please resubmit with the missing information within 14 calendar days [GEN-004]." if any(c.rule_id == "GEN-004" for c in citations) else " Please resubmit with the missing information."
    if not checks:
        return f"Additional information is required: the requested service could not be matched to a procedure in the policy. Please provide the CPT/HCPCS code [GEN-004]."
    return f"Additional information is required before a decision on {what} for {who}: {items}.{tail} This is not a denial [GEN-006]."


async def explain(state: AgentState) -> AgentState:
    kb = get_kb()
    decision, checks = state["decision"], state.get("checks", [])
    citations = _citations(kb, decision, checks, state["rules"])
    missing = list(state.get("missing", [])) + [c.detail for c in checks if c.status == CheckStatus.MISSING_INFO]
    reasoning = [f"[{c.rule_id}] {c.title}: {c.status.value} - {c.detail}" for c in checks if c.status != CheckStatus.NOT_APPLICABLE]
    reasoning.append(f"Decision rule: any failed hard criterion -> DENY; else any missing item -> REQUEST_INFO; else APPROVE => {decision.value}.")
    if not checks:
        reasoning = ["Procedure could not be resolved from code or description; the agent does not guess a procedure."] + reasoning
    answer = _template_answer(state, decision, checks, citations, missing)
    source = "template"
    if not state.get("force_template") and llm.provider() != "offline":
        payload = {
            "decision": decision.value,
            "procedure": state["procedure"]["name"] if state.get("procedure") else None,
            "allowed_rule_ids": [c.rule_id for c in citations],
            "rule_checks": [c.model_dump(mode="json") for c in checks if c.status != CheckStatus.NOT_APPLICABLE],
            "missing": missing,
        }
        out = await llm.complete_json(llm.ANSWER_SYSTEM, json.dumps(payload))
        if out and isinstance(out.get("answer"), str) and out["answer"].strip():
            answer, source = out["answer"].strip(), f"llm:{llm.provider()}"
    return {
        "citations": citations,
        "missing": missing,
        "reasoning": reasoning,
        "insights": _insights(kb, state, decision, checks),
        "subgraph": _subgraph(kb, state, decision, checks),
        "answer": answer,
        "answer_source": source,
        "trace": [_t("explain", answer_source=source, citations=[c.rule_id for c in citations])],
    }


def verify(state: AgentState) -> AgentState:
    kb = get_kb()
    report = verify_decision(
        kb,
        state["decision"],
        state.get("checks", []),
        state["citations"],
        {r["id"] for r in state["rules"]},
        state["answer"],
    )
    upd: AgentState = {"guardrails": report, "trace": [_t("verify", passed=report.passed, violations=report.violations)]}
    if not report.passed and state["answer_source"] != "template":
        upd["force_template"] = True  # retry explain with the grounded template answer
    return upd


def finalize(state: AgentState) -> AgentState:
    req, m, proc = state["request"], state.get("member"), state.get("procedure")
    member = {}
    if m:
        member = {"member_id": m["member_id"], "plan": m["plan_id"], "age": member_age(m, req.date_of_service), "coverage": f"{m['coverage_start']} to {m['coverage_end']}"}
    result = PreauthDecision(
        request_id=state["request_id"],
        decision=state["decision"],
        answer=state["answer"],
        reasoning=state["reasoning"],
        citations=state["citations"],
        rule_checks=state.get("checks", []),
        missing_information=state["missing"],
        related_insights=state["insights"],
        extracted_facts=state.get("extracted", []),
        subgraph=state["subgraph"],
        guardrails=state["guardrails"],
        procedure={"code": proc["code"], "name": proc["name"], "requires_preauth": proc["requires_preauth"], "resolved_by": state["resolution"]["method"]} if proc else {"resolved_by": "unresolved"},
        member=member,
        policy_version=get_kb().version,
        llm_provider=llm.provider(),
        trace=[],
    )
    return {"result": result}


# ============================================================================ wiring


def _after_intake(state: AgentState) -> str:
    return "extract_facts" if state.get("procedure") else "request_procedure"


def _after_verify(state: AgentState) -> str:
    return "explain" if state.get("force_template") and state["answer_source"] != "template" else "finalize"


def build_graph():
    g = StateGraph(AgentState)
    g.add_node("intake", intake)
    g.add_node("extract_facts", extract_facts)
    g.add_node("retrieve_policy", retrieve_policy)
    g.add_node("evaluate_rules", evaluate_rules)
    g.add_node("decide", decide)
    g.add_node("request_procedure", request_procedure)
    g.add_node("explain", explain)
    g.add_node("verify", verify)
    g.add_node("finalize", finalize)
    g.add_edge(START, "intake")
    g.add_conditional_edges("intake", _after_intake, ["extract_facts", "request_procedure"])
    g.add_edge("extract_facts", "retrieve_policy")
    g.add_edge("retrieve_policy", "evaluate_rules")
    g.add_edge("evaluate_rules", "decide")
    g.add_edge("decide", "explain")
    g.add_edge("request_procedure", "explain")
    g.add_edge("explain", "verify")
    g.add_conditional_edges("verify", _after_verify, ["explain", "finalize"])
    g.add_edge("finalize", END)
    return g.compile()


AGENT = build_graph()


async def run_agent(req: PreauthRequest) -> PreauthDecision:
    state = await AGENT.ainvoke({"request": req, "trace": []})
    result: PreauthDecision = state["result"]
    result.trace = state["trace"]
    return result
