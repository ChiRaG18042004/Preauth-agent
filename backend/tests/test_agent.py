import asyncio
import json
from pathlib import Path

import pytest

from app.agent import llm
from app.agent.graph import run_agent
from app.agent.guardrails import verify_decision, verify_llm_facts
from app.agent.tools import extract_facts_regex
from app.knowledge.store import get_kb
from app.schemas import CheckStatus, Citation, DecisionType, PreauthRequest, RuleCheck

CASES = json.loads((Path(__file__).resolve().parents[2] / "evaluation" / "cases.json").read_text())


def run(req: dict):
    return asyncio.run(run_agent(PreauthRequest(**req)))


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "offline")


# ---------------------------------------------------------------- evaluation cases


@pytest.mark.parametrize("case", CASES, ids=[c["id"] for c in CASES])
def test_synthetic_case(case):
    res = run(case["request"])
    assert res.decision.value == case["expected_decision"]
    assert res.guardrails.passed, res.guardrails.violations
    cited = {c.rule_id for c in res.citations}
    assert set(case["expected_rule_ids"]) <= cited
    kb = get_kb()
    for c in res.citations:  # every citation is verbatim policy text
        assert c.quote == kb.get_rule(c.rule_id)["text"]


def test_unknown_member_requests_info():
    req = dict(CASES[0]["request"], member_id="M9999")
    res = run(req)
    assert res.decision == DecisionType.REQUEST_INFO
    assert any("not found" in m for m in res.missing_information)


def test_explicit_fields_override_notes():
    req = json.loads(json.dumps(CASES[1]["request"]))  # TC02: 2 weeks in notes -> DENY
    req["clinical"]["conservative_therapy_weeks"] = 8
    assert run(req).decision == DecisionType.APPROVE


def test_subgraph_is_connected_to_decision():
    res = run(CASES[5]["request"])  # TC06 BMI deny
    ids = {n.id for n in res.subgraph.nodes}
    assert "decision" in ids
    assert any(e.target == "decision" and e.source == "rule:ORT-TKA-04" for e in res.subgraph.edges)
    for e in res.subgraph.edges:
        assert e.source in ids and e.target in ids


# ---------------------------------------------------------------- extraction


def test_negated_red_flags_are_ignored():
    facts = extract_facts_regex("Denies saddle anesthesia or bladder dysfunction. 3 weeks of physical therapy.")
    assert not [f for f in facts if f.field == "red_flags"]
    assert any(f.field == "conservative_therapy_weeks" and f.value == 3 for f in facts)


def test_months_converted_and_roman_grade():
    facts = {f.field: f.value for f in extract_facts_regex("KL grade III. 3 months of physical therapy. BMI 28.")}
    assert facts["conservative_therapy_weeks"] == 12
    assert facts["kl_grade"] == 3
    assert facts["bmi"] == 28.0


# ---------------------------------------------------------------- guardrails


def _checks():
    return [RuleCheck(rule_id="IMG-LS-02", title="t", status=CheckStatus.NOT_MET, detail="d", on_fail=DecisionType.DENY)]


def _cite(rule_id, quote=None):
    r = get_kb().get_rule(rule_id)
    return Citation(rule_id=rule_id, section="s", title="t", quote=quote if quote is not None else (r["text"] if r else "x"))


def test_guardrail_rejects_invented_rule():
    rep = verify_decision(get_kb(), DecisionType.DENY, _checks(), [_cite("IMG-LS-02"), _cite("FAKE-99")], {"IMG-LS-02"}, "Denied [IMG-LS-02]")
    assert not rep.passed and any("FAKE-99" in v for v in rep.violations)


def test_guardrail_rejects_altered_quote():
    rep = verify_decision(get_kb(), DecisionType.DENY, _checks(), [_cite("IMG-LS-02", "Any MRI is fine.")], {"IMG-LS-02"}, "Denied [IMG-LS-02]")
    assert not rep.passed


def test_guardrail_rejects_inconsistent_decision():
    rep = verify_decision(get_kb(), DecisionType.APPROVE, _checks(), [_cite("IMG-LS-02")], {"IMG-LS-02"}, "Approved [IMG-LS-02]")
    assert any("inconsistent" in v for v in rep.violations)


def test_guardrail_rejects_uncited_rule_in_answer():
    rep = verify_decision(get_kb(), DecisionType.DENY, _checks(), [_cite("IMG-LS-02")], {"IMG-LS-02"}, "Denied per [ORT-TKA-04]")
    assert any("uncited" in v for v in rep.violations)


def test_llm_facts_need_verbatim_evidence():
    notes = "Completed 8 weeks of physical therapy. BMI 31."
    kept, rejected = verify_llm_facts(
        notes,
        [
            {"field": "conservative_therapy_weeks", "value": 8, "evidence_span": "8 weeks of physical therapy"},
            {"field": "bmi", "value": 45, "evidence_span": "BMI 31"},  # value not in span
            {"field": "kl_grade", "value": 4, "evidence_span": "KL grade 4"},  # span not in notes
            {"field": "favourite_color", "value": "blue", "evidence_span": "BMI 31"},  # unknown field
        ],
    )
    assert [f.field for f in kept] == ["conservative_therapy_weeks"]
    assert len(rejected) == 3


def test_hallucinating_llm_answer_falls_back_to_template(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "groq")
    monkeypatch.setenv("GROQ_API_KEY", "test")

    async def fake(system, user, timeout=30.0):
        if system == llm.EXTRACT_SYSTEM:
            return {"facts": [{"field": "conservative_therapy_weeks", "value": 52, "evidence_span": "52 weeks of PT"}]}
        return {"answer": "Approved under policy [XYZ-999]."}

    monkeypatch.setattr(llm, "complete_json", fake)
    res = run(CASES[1]["request"])  # TC02 -> DENY
    assert res.decision == DecisionType.DENY  # invented 52 weeks was rejected
    assert "XYZ-999" not in res.answer
    assert res.guardrails.passed
    assert any(t.get("step") == "verify" and not t["passed"] for t in res.trace)  # first answer was caught
