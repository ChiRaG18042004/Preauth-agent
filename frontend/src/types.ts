export type Decision = "APPROVE" | "DENY" | "REQUEST_INFO";
export type CheckStatus = "MET" | "NOT_MET" | "MISSING_INFO" | "NOT_APPLICABLE";

export interface Citation { rule_id: string; section: string; title: string; quote: string; status: CheckStatus | null }
export interface RuleCheck { rule_id: string; title: string; status: CheckStatus; detail: string; evidence: string[]; on_fail: Decision | null }
export interface Insight { kind: string; text: string; node_ids: string[] }
export interface ExtractedFact { field: string; value: unknown; source: string; evidence_span: string | null }
export interface GNode { id: string; label: string; type: string; status: string | null; data: Record<string, unknown> }
export interface GEdge { id: string; source: string; target: string; label: string }

export interface PreauthDecision {
  request_id: string;
  decision: Decision;
  answer: string;
  reasoning: string[];
  citations: Citation[];
  rule_checks: RuleCheck[];
  missing_information: string[];
  related_insights: Insight[];
  extracted_facts: ExtractedFact[];
  subgraph: { nodes: GNode[]; edges: GEdge[] };
  guardrails: { passed: boolean; checks: string[]; violations: string[] };
  procedure: Record<string, unknown>;
  member: Record<string, unknown>;
  policy_version: string;
  llm_provider: string;
}

export interface Case { id: string; title: string; expected_decision: Decision; request: Record<string, unknown> }
export interface StepEvent { node: string; label: string; elapsed_ms: number; decision?: Decision }
export interface ToolEvent { step: string; tool: string; args?: Record<string, unknown>; result?: unknown; detail?: string }
