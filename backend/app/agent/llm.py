"""Optional LLM client (Groq or Gemini) over plain HTTP.

The service runs fully offline when no key is set. With a key, the LLM is used
for two bounded jobs only:
  1. extracting clinical facts from free-text notes (each with an evidence span), and
  2. phrasing the provider-facing answer from the already-made decision.
Both outputs pass through guardrails before use (see guardrails.py).
"""

from __future__ import annotations

import json
import logging
import os
from typing import Any

import httpx

log = logging.getLogger(__name__)


def _load_dotenv() -> None:
    """Load KEY=VALUE lines from the repo-root .env (no extra dependency). Real env vars win."""
    from pathlib import Path

    env = Path(__file__).resolve().parents[3] / ".env"
    if env.exists():
        for line in env.read_text().splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                if v.strip():
                    os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


_load_dotenv()

GROQ_URL = "https://api.groq.com/openai/v1/chat/completions"
GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"


def provider() -> str:
    forced = os.getenv("LLM_PROVIDER", "").lower()
    if forced == "offline":
        return "offline"
    if forced in ("groq", "") and os.getenv("GROQ_API_KEY"):
        return "groq"
    if forced in ("gemini", "") and os.getenv("GEMINI_API_KEY"):
        return "gemini"
    return "offline"


async def complete_json(system: str, user: str, timeout: float = 30.0) -> dict[str, Any] | None:
    """Ask the configured LLM for a JSON object. Returns None offline or on any failure."""
    p = provider()
    if p == "offline":
        return None
    try:
        async with httpx.AsyncClient(timeout=timeout) as client:
            if p == "groq":
                r = await client.post(
                    GROQ_URL,
                    headers={"Authorization": f"Bearer {os.environ['GROQ_API_KEY']}"},
                    json={
                        "model": os.getenv("GROQ_MODEL", "openai/gpt-oss-120b"),
                        "temperature": 0,
                        "response_format": {"type": "json_object"},
                        "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
                    },
                )
                r.raise_for_status()
                text = r.json()["choices"][0]["message"]["content"]
            else:
                model = os.getenv("GEMINI_MODEL", "gemini-3.8-flash")
                r = await client.post(
                    GEMINI_URL.format(model=model),
                    headers={"x-goog-api-key": os.environ["GEMINI_API_KEY"]},
                    json={
                        "systemInstruction": {"parts": [{"text": system}]},
                        "contents": [{"role": "user", "parts": [{"text": user}]}],
                        "generationConfig": {"temperature": 0, "responseMimeType": "application/json"},
                    },
                )
                r.raise_for_status()
                text = r.json()["candidates"][0]["content"]["parts"][0]["text"]
        return json.loads(text)
    except Exception as exc:  # network, quota, malformed JSON: fall back to deterministic path
        log.warning("LLM call failed (%s); using deterministic fallback", exc)
        return None


EXTRACT_SYSTEM = """You extract clinical facts from a provider's note for a health-insurance preauthorization.
Return JSON: {"facts": [{"field": ..., "value": ..., "evidence_span": ...}]}.
Allowed fields and value types:
- conservative_therapy_weeks (int, convert months to weeks x4)
- bmi (number)
- kl_grade (int 0-4, Kellgren-Lawrence)
- supervised_weight_program_months (int)
- prior_treatments (list of drug names, lowercase)
- prior_treatment_months (int)
- red_flags (list of short lowercase phrases)
- comorbidities (list of short lowercase phrases)
Rules: evidence_span MUST be copied verbatim from the note. Do not infer facts that are not written.
Ignore negated findings (e.g. "denies saddle anesthesia"). Omit fields that are not present."""


ANSWER_SYSTEM = """You write the provider-facing summary of a preauthorization decision that has ALREADY been made.
You must not change the decision. Only cite rule ids from the list you are given, in square brackets, e.g. [IMG-LS-02].
Do not mention any policy, threshold or rule that is not in the given rule checks.
Return JSON: {"answer": "<2-4 sentence direct answer>"}"""
