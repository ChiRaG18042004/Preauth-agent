"""Policy knowledge base: rule store, knowledge graph and a small lexical retriever.

The knowledge base is the single source of truth. Every rule id, quote and
threshold the agent uses comes from `data/policy.json`; the guardrails reject
anything that does not resolve back to this store.
"""

from __future__ import annotations

import json
import math
import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import date
from functools import lru_cache
from pathlib import Path
from typing import Any

DATA_DIR = Path(__file__).parent / "data"

# Rules applied to every request, whatever the procedure.
UNIVERSAL_RULES = ["GEN-001", "GEN-002", "GEN-005", "GEN-006"]

_TOKEN = re.compile(r"[a-z0-9]+")


# Generic words that say nothing about *which* service is requested.
_STOP = {"a", "an", "the", "of", "for", "and", "with", "to", "in", "on", "procedure", "service",
         "treatment", "request", "patient", "test", "surgery", "category"}


def _tokens(text: str) -> list[str]:
    return [t for t in _TOKEN.findall(text.lower()) if t not in _STOP]


@dataclass
class KnowledgeBase:
    policy: dict[str, Any]
    members: dict[str, dict[str, Any]]
    rules: dict[str, dict[str, Any]] = field(init=False)
    procedures: dict[str, dict[str, Any]] = field(init=False)
    plans: dict[str, dict[str, Any]] = field(init=False)
    adjacency: dict[str, list[tuple[str, str]]] = field(init=False)
    node_meta: dict[str, dict[str, Any]] = field(init=False)

    def __post_init__(self) -> None:
        self.rules = {r["id"]: r for r in self.policy["rules"]}
        self.procedures = {p["code"]: p for p in self.policy["procedures"]}
        self.plans = {p["id"]: p for p in self.policy["plans"]}
        self._build_graph()
        self._build_index()

    # ------------------------------------------------------------------ lookups
    @property
    def version(self) -> str:
        return f'{self.policy["policy_id"]} v{self.policy["version"]}'

    def get_member(self, member_id: str) -> dict[str, Any] | None:
        return self.members.get(member_id)

    def get_procedure(self, code: str | None) -> dict[str, Any] | None:
        return self.procedures.get((code or "").strip().upper())

    def get_rule(self, rule_id: str) -> dict[str, Any] | None:
        return self.rules.get(rule_id)

    def rules_for_procedure(self, code: str) -> list[dict[str, Any]]:
        proc = self.procedures[code]
        ids = list(dict.fromkeys(UNIVERSAL_RULES + proc["rules"]))
        if not proc["requires_preauth"]:
            ids = [i for i in ids if i != "GEN-004"]
        return [self.rules[i] for i in ids]

    # ------------------------------------------------------------------ graph
    def _add_edge(self, a: str, b: str, label: str) -> None:
        self.adjacency[a].append((b, label))
        self.adjacency[b].append((a, f"~{label}"))

    def _build_graph(self) -> None:
        """Typed knowledge graph: plan / procedure / rule / diagnosis / document nodes."""
        self.adjacency = defaultdict(list)
        self.node_meta = {}
        for plan in self.plans.values():
            self.node_meta[f"plan:{plan['id']}"] = {"type": "plan", "label": plan["name"]}
        for rule in self.rules.values():
            nid = f"rule:{rule['id']}"
            self.node_meta[nid] = {"type": "rule", "label": f"{rule['id']} {rule['title']}"}
            crit = rule.get("criterion", {})
            for code in crit.get("codes", []):
                did = f"dx:{code}"
                self.node_meta[did] = {"type": "diagnosis", "label": code}
                self._add_edge(nid, did, "covers_dx")
            for doc in crit.get("documents", []) + ([crit["prior_document"]] if crit.get("prior_document") else []):
                did = f"doc:{doc}"
                self.node_meta[did] = {"type": "document", "label": doc.replace("_", " ")}
                self._add_edge(nid, did, "requires_doc")
        for proc in self.procedures.values():
            pid = f"proc:{proc['code']}"
            self.node_meta[pid] = {"type": "procedure", "label": f"{proc['code']} {proc['name']}"}
            for rid in proc["rules"]:
                self._add_edge(pid, f"rule:{rid}", "governed_by")
            for alt in proc.get("alternatives", []):
                self._add_edge(pid, f"proc:{alt}", "alternative")
        for plan in self.plans.values():
            for code in plan.get("excluded_procedures", []):
                self._add_edge(f"plan:{plan['id']}", f"proc:{code}", "excludes")
        # cross references between rules (e.g. a rule text naming a CPT code)
        for rule in self.rules.values():
            for code in re.findall(r"CPT (\w+)", rule["text"]):
                if code in self.procedures:
                    self._add_edge(f"rule:{rule['id']}", f"proc:{code}", "references")

    def neighbors(self, node_id: str) -> list[tuple[str, str]]:
        return list(self.adjacency.get(node_id, []))

    # ------------------------------------------------------------------ retrieval
    def _build_index(self) -> None:
        """BM25 index over procedures (name + keywords + rule text). No external vector DB needed."""
        self._docs: list[tuple[str, list[str]]] = []
        for proc in self.procedures.values():
            text = " ".join(
                [proc["name"], proc["category"], " ".join(proc["keywords"])]
                + [self.rules[r]["title"] for r in proc["rules"] if not r.startswith("GEN")]
            )
            self._docs.append((proc["code"], _tokens(text)))
        self._df: Counter[str] = Counter()
        for _, toks in self._docs:
            self._df.update(set(toks))
        self._avgdl = sum(len(t) for _, t in self._docs) / max(len(self._docs), 1)

    def search_procedures(self, query: str, k: int = 3) -> list[tuple[str, float]]:
        q = _tokens(query)
        n = len(self._docs)
        scores = []
        for code, toks in self._docs:
            tf = Counter(toks)
            s = 0.0
            for term in q:
                if term not in tf:
                    continue
                idf = math.log(1 + (n - self._df[term] + 0.5) / (self._df[term] + 0.5))
                f = tf[term]
                s += idf * f * 2.2 / (f + 1.2 * (0.25 + 0.75 * len(toks) / self._avgdl))
            if s > 0:
                scores.append((code, round(s, 3)))
        return sorted(scores, key=lambda x: -x[1])[:k]


def member_age(member: dict[str, Any], on: date) -> int:
    dob = date.fromisoformat(member["dob"])
    return on.year - dob.year - ((on.month, on.day) < (dob.month, dob.day))


@lru_cache(maxsize=1)
def get_kb() -> KnowledgeBase:
    policy = json.loads((DATA_DIR / "policy.json").read_text())
    members = {m["member_id"]: m for m in json.loads((DATA_DIR / "members.json").read_text())}
    return KnowledgeBase(policy=policy, members=members)
