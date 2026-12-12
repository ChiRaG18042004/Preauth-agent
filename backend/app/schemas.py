"""Pydantic models: the API contract and the structured decision output."""

from __future__ import annotations

from datetime import date
from enum import Enum
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator


class DecisionType(str, Enum):
    APPROVE = "APPROVE"
    DENY = "DENY"
    REQUEST_INFO = "REQUEST_INFO"


class CheckStatus(str, Enum):
    MET = "MET"
    NOT_MET = "NOT_MET"
    MISSING_INFO = "MISSING_INFO"
    NOT_APPLICABLE = "NOT_APPLICABLE"


# --------------------------------------------------------------------------- request


class ClinicalInfo(BaseModel):
    """Structured clinical facts. Any field left empty may be extracted from `notes`."""

    notes: str = Field("", description="Free-text clinical notes from the requesting provider.")
    conservative_therapy_weeks: int | None = Field(None, ge=0, le=520)
    red_flags: list[str] = Field(default_factory=list)
    prior_treatments: list[str] = Field(default_factory=list, description="e.g. 'methotrexate'")
    prior_treatment_months: int | None = Field(None, ge=0, le=600)
    comorbidities: list[str] = Field(default_factory=list)
    bmi: float | None = Field(None, gt=10, lt=100)
    kl_grade: int | None = Field(None, ge=0, le=4, description="Kellgren-Lawrence grade")
    supervised_weight_program_months: int | None = Field(None, ge=0, le=120)


class ProviderInfo(BaseModel):
    npi: str = Field(..., pattern=r"^\d{10}$")
    name: str = ""
    in_network: bool = True


class PreauthRequest(BaseModel):
    request_id: str | None = None
    member_id: str = Field(..., pattern=r"^M\d{4}$")
    procedure_code: str | None = Field(None, description="CPT/HCPCS code. Optional if description is given.")
    procedure_description: str = ""
    diagnosis_codes: list[str] = Field(default_factory=list, description="ICD-10-CM codes")
    date_of_service: date
    urgency: Literal["routine", "urgent"] = "routine"
    provider: ProviderInfo
    clinical: ClinicalInfo = Field(default_factory=ClinicalInfo)
    documents: list[str] = Field(
        default_factory=list,
        description="Attached document types, e.g. clinical_notes, xray_report, imaging_report.",
    )

    @field_validator("diagnosis_codes")
    @classmethod
    def _upper_codes(cls, v: list[str]) -> list[str]:
        return [c.strip().upper() for c in v if c.strip()]

    @field_validator("documents")
    @classmethod
    def _norm_docs(cls, v: list[str]) -> list[str]:
        return [d.strip().lower() for d in v if d.strip()]


# --------------------------------------------------------------------------- output


class Citation(BaseModel):
    """A source node: a policy rule the decision relies on, quoted verbatim."""

    rule_id: str
    section: str
    title: str
    quote: str
    status: CheckStatus | None = None


class RuleCheck(BaseModel):
    rule_id: str
    title: str
    status: CheckStatus
    detail: str
    evidence: list[str] = Field(default_factory=list, description="Facts from the request used by the check")
    on_fail: DecisionType | None = None


class ExtractedFact(BaseModel):
    field: str
    value: Any
    source: Literal["request", "notes_regex", "notes_llm"]
    evidence_span: str | None = Field(None, description="Verbatim text in the notes supporting the value")


class Insight(BaseModel):
    """Related insight drawn from a neighbouring node in the policy graph."""

    kind: Literal["alternative", "next_step", "appeal", "related_rule", "info"]
    text: str
    node_ids: list[str]


class GraphNode(BaseModel):
    id: str
    label: str
    type: Literal["plan", "procedure", "rule", "diagnosis", "document", "member", "decision"]
    status: CheckStatus | DecisionType | None = None
    data: dict[str, Any] = Field(default_factory=dict)


class GraphEdge(BaseModel):
    id: str
    source: str
    target: str
    label: str


class Subgraph(BaseModel):
    nodes: list[GraphNode]
    edges: list[GraphEdge]


class GuardrailReport(BaseModel):
    passed: bool
    checks: list[str] = Field(default_factory=list)
    violations: list[str] = Field(default_factory=list)


class PreauthDecision(BaseModel):
    """Final structured output of the agent."""

    request_id: str
    decision: DecisionType
    answer: str = Field(..., description="Direct, one-paragraph answer for the provider")
    reasoning: list[str] = Field(..., description="Step-by-step reasoning, each step tied to a rule")
    citations: list[Citation]
    rule_checks: list[RuleCheck]
    missing_information: list[str] = Field(default_factory=list)
    related_insights: list[Insight] = Field(default_factory=list)
    extracted_facts: list[ExtractedFact] = Field(default_factory=list)
    subgraph: Subgraph
    guardrails: GuardrailReport
    procedure: dict[str, Any] = Field(default_factory=dict)
    member: dict[str, Any] = Field(default_factory=dict)
    policy_version: str
    llm_provider: str = Field(..., description="'offline' when no LLM key is configured")
    trace: list[dict[str, Any]] = Field(default_factory=list, description="Agent steps and tool calls")


class StreamEvent(BaseModel):
    """One server-sent event from /preauth/stream."""

    event: Literal["step", "tool_call", "token", "decision", "error"]
    data: dict[str, Any]
