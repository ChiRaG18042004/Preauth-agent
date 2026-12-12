import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.main import app

CASES = json.loads((Path(__file__).resolve().parents[2] / "evaluation" / "cases.json").read_text())
client = TestClient(app)


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "offline")


def test_health():
    r = client.get("/api/health")
    assert r.status_code == 200 and r.json()["llm_provider"] == "offline"


def test_preauth_structured_output():
    r = client.post("/api/preauth", json=CASES[0]["request"])
    assert r.status_code == 200
    body = r.json()
    assert body["decision"] == "APPROVE"
    for key in ("answer", "citations", "related_insights", "subgraph", "guardrails", "rule_checks"):
        assert key in body


def test_invalid_request_is_rejected():
    bad = dict(CASES[0]["request"], member_id="not-an-id")
    assert client.post("/api/preauth", json=bad).status_code == 422


def test_stream_emits_steps_tokens_and_decision():
    events = []
    with client.stream("POST", "/api/preauth/stream", json=CASES[1]["request"]) as r:
        assert r.headers["content-type"].startswith("text/event-stream")
        for line in r.iter_lines():
            if line.startswith("event:"):
                events.append(line.split(":", 1)[1].strip())
    assert "step" in events and "tool_call" in events and "token" in events
    assert events[-1] == "decision"


def test_schema_and_policy_endpoints():
    s = client.get("/api/schema").json()
    assert "decision" in s and "request" in s
    assert client.get("/api/policy/rules/IMG-LS-02").status_code == 200
    assert client.get("/api/policy/rules/NOPE-1").status_code == 404
    assert client.get("/api/policy/search", params={"q": "knee replacement"}).json()[0]["code"] == "27447"
    assert len(client.get("/api/cases").json()) == len(CASES)
