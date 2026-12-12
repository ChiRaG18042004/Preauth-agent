import { Fragment, useEffect, useMemo, useState, type ReactNode } from "react";
import GraphView from "./GraphView";
import type { Case, PreauthDecision, StepEvent, ToolEvent } from "./types";

type Member = { member_id: string; name: string; plan_id: string; dob: string; sex: string };
type Proc = { code: string; name: string; requires_preauth: boolean };
type Tab = "citations" | "checks" | "insights" | "notes" | "trace" | "json";

const VERDICT: Record<string, string> = { APPROVE: "Approved", DENY: "Denied", REQUEST_INFO: "More info needed" };
const PLAN: Record<string, string> = { GOLD_PPO: "Gold PPO", SILVER_HMO: "Silver HMO" };

const STEPS: { key: string; label: string; nodes: string[] }[] = [
  { key: "intake", label: "Intake", nodes: ["intake"] },
  { key: "facts", label: "Read notes", nodes: ["extract_facts"] },
  { key: "retrieve", label: "Retrieve", nodes: ["retrieve_policy"] },
  { key: "evaluate", label: "Check rules", nodes: ["evaluate_rules"] },
  { key: "decide", label: "Decide", nodes: ["decide", "request_procedure"] },
  { key: "explain", label: "Explain", nodes: ["explain"] },
  { key: "verify", label: "Verify", nodes: ["verify", "finalize"] },
];

async function* sse(res: Response): AsyncGenerator<{ event: string; data: any }> {
  const reader = res.body!.getReader();
  const dec = new TextDecoder();
  let buf = "";
  for (;;) {
    const { value, done } = await reader.read();
    if (done) break;
    buf += dec.decode(value, { stream: true });
    let i: number;
    while ((i = buf.indexOf("\n\n")) >= 0) {
      const block = buf.slice(0, i);
      buf = buf.slice(i + 2);
      const ev = /^event: (.*)$/m.exec(block)?.[1] ?? "message";
      const data = /^data: (.*)$/m.exec(block)?.[1];
      if (data) yield { event: ev, data: JSON.parse(data) };
    }
  }
}

function highlightSpans(text: string, spans: string[]): ReactNode[] {
  const ranges: [number, number][] = [];
  const low = text.toLowerCase();
  spans.forEach((s) => {
    const i = low.indexOf(s.toLowerCase());
    if (i >= 0) ranges.push([i, i + s.length]);
  });
  ranges.sort((a, b) => a[0] - b[0]);
  const out: ReactNode[] = [];
  let pos = 0;
  ranges.forEach(([a, b], k) => {
    if (a < pos) return;
    out.push(text.slice(pos, a), <mark key={k}>{text.slice(a, b)}</mark>);
    pos = b;
  });
  out.push(text.slice(pos));
  return out;
}

export default function App() {
  const [cases, setCases] = useState<Case[]>([]);
  const [members, setMembers] = useState<Record<string, Member>>({});
  const [procs, setProcs] = useState<Record<string, Proc>>({});
  const [activeCase, setActiveCase] = useState("");
  const [requestText, setRequestText] = useState("");
  const [editing, setEditing] = useState(false);
  const [health, setHealth] = useState<{ policy_version: string; llm_provider: string } | null>(null);
  const [running, setRunning] = useState(false);
  const [steps, setSteps] = useState<StepEvent[]>([]);
  const [toolCalls, setToolCalls] = useState<ToolEvent[]>([]);
  const [answer, setAnswer] = useState("");
  const [result, setResult] = useState<PreauthDecision | null>(null);
  const [error, setError] = useState("");
  const [tab, setTab] = useState<Tab>("citations");
  const [highlight, setHighlight] = useState<string[]>([]);

  useEffect(() => {
    fetch("/api/health").then((r) => r.json()).then(setHealth).catch(() => setError("The API isn't responding. Start it with: uvicorn app.main:app --port 8000"));
    fetch("/api/members").then((r) => r.json()).then((m: Member[]) => setMembers(Object.fromEntries(m.map((x) => [x.member_id, x]))));
    fetch("/api/policy").then((r) => r.json()).then((p: { procedures: Proc[] }) => setProcs(Object.fromEntries(p.procedures.map((x) => [x.code, x]))));
    fetch("/api/cases").then((r) => r.json()).then((c: Case[]) => {
      setCases(c);
      if (c.length) pick(c[0]);
    });
  }, []);

  function reset() {
    setSteps([]);
    setToolCalls([]);
    setAnswer("");
    setResult(null);
    setHighlight([]);
    setError("");
  }

  function pick(c: Case) {
    setActiveCase(c.id);
    setRequestText(JSON.stringify(c.request, null, 2));
    reset();
  }

  const parsed = useMemo(() => {
    try {
      return JSON.parse(requestText) as Record<string, any>;
    } catch {
      return null;
    }
  }, [requestText]);

  async function run() {
    if (!parsed) {
      setError("The request isn't valid JSON. Fix it in the editor and run again.");
      setEditing(true);
      return;
    }
    reset();
    setRunning(true);
    setTab("citations");
    try {
      const res = await fetch("/api/preauth/stream", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(parsed) });
      if (!res.ok) {
        const detail = await res.json().catch(() => ({}));
        const msgs = Array.isArray(detail.detail) ? detail.detail.map((d: any) => `${d.loc?.slice(1).join(".")}: ${d.msg}`).join("; ") : JSON.stringify(detail);
        throw new Error(`The request was rejected (${res.status}). ${msgs}`);
      }
      for await (const { event, data } of sse(res)) {
        if (event === "step") setSteps((s) => [...s, data]);
        else if (event === "tool_call") setToolCalls((t) => [...t, data]);
        else if (event === "token") setAnswer((a) => a + data.text);
        else if (event === "decision") setResult(data);
        else if (event === "error") throw new Error(data.message);
      }
    } catch (e) {
      setError(String((e as Error).message ?? e));
    } finally {
      setRunning(false);
    }
  }

  const doneNodes = new Set(steps.map((s) => s.node));
  const unresolved = doneNodes.has("request_procedure");
  const stepState = (s: (typeof STEPS)[number]) => {
    if (unresolved && ["facts", "retrieve", "evaluate"].includes(s.key)) return "skipped";
    if (s.nodes.some((n) => doneNodes.has(n))) return "done";
    const firstPending = STEPS.find((x) => !x.nodes.some((n) => doneNodes.has(n)) && !(unresolved && ["facts", "retrieve", "evaluate"].includes(x.key)));
    return running && firstPending?.key === s.key ? "active" : "idle";
  };
  const ruleCalls = toolCalls.filter((t) => t.tool === "evaluate_rule");
  const elapsed = steps.length ? steps[steps.length - 1].elapsed_ms : null;

  const member = parsed ? members[parsed.member_id] : undefined;
  const proc = parsed?.procedure_code ? procs[parsed.procedure_code] : undefined;
  const expected = cases.find((c) => c.id === activeCase)?.expected_decision;
  const evidenceSpans = result?.extracted_facts.map((f) => f.evidence_span ?? "").filter(Boolean) ?? [];

  const renderAnswer = (text: string) =>
    text.split(/(\[[A-Z]{2,3}(?:-[A-Z]{2,3})?-\d{2,3}\])/).map((part, i) => {
      const m = /^\[(.+)\]$/.exec(part);
      if (!m) return <Fragment key={i}>{part}</Fragment>;
      return (
        <button key={i} className="ref" onMouseEnter={() => setHighlight([`rule:${m[1]}`])} onMouseLeave={() => setHighlight([])} onFocus={() => setHighlight([`rule:${m[1]}`])} onBlur={() => setHighlight([])} onClick={() => setTab("citations")}>
          {m[1]}
        </button>
      );
    });

  return (
    <div className="shell">
      <nav className="rail" aria-label="Cases">
        <div className="brand">
          <svg viewBox="0 0 32 32" aria-hidden="true"><rect x="3" y="3" width="26" height="26" rx="7" /><path d="M16 9v14M9 16h14" /></svg>
          <div>
            <strong>Preauth Desk</strong>
            <span>Policy-grounded review agent</span>
          </div>
        </div>
        <p className="rail-head">Synthetic requests <span>{cases.length}</span></p>
        <ul className="case-list">
          {cases.map((c) => (
            <li key={c.id}>
              <button className={`case o-${c.expected_decision} ${c.id === activeCase ? "is-active" : ""}`} onClick={() => pick(c)} aria-current={c.id === activeCase}>
                <span className="case-id">{c.id}</span>
                <span className="case-title">{c.title}</span>
                <span className="case-exp">{VERDICT[c.expected_decision]}</span>
              </button>
            </li>
          ))}
        </ul>
        {health && (
          <div className="rail-foot">
            <span>Policy {health.policy_version}</span>
            <span className={`model m-${health.llm_provider}`}>{health.llm_provider === "offline" ? "Offline mode" : `LLM: ${health.llm_provider}`}</span>
          </div>
        )}
      </nav>

      <main>
        <section className="request" aria-label="Request">
          <div className="req-main">
            <p className="req-kicker">{activeCase ? `Case ${activeCase}` : "Custom request"}{parsed?.urgency === "urgent" && <span className="urgent">Urgent</span>}</p>
            <h1>{proc ? proc.name : parsed?.procedure_description || "Procedure not specified"}</h1>
            <dl className="req-facts">
              <div><dt>Member</dt><dd>{member ? `${member.name}, ${member.member_id}` : parsed?.member_id ?? "n/a"}</dd></div>
              <div><dt>Plan</dt><dd>{member ? PLAN[member.plan_id] : "Unknown"}</dd></div>
              <div><dt>Procedure</dt><dd>{parsed?.procedure_code ? `CPT ${parsed.procedure_code}` : "No code"}</dd></div>
              <div><dt>Diagnosis</dt><dd>{parsed?.diagnosis_codes?.join(", ") || "None"}</dd></div>
              <div><dt>Provider</dt><dd>{parsed?.provider?.in_network === false ? "Out of network" : "In network"}</dd></div>
              <div><dt>Service date</dt><dd>{parsed?.date_of_service ?? "n/a"}</dd></div>
            </dl>
          </div>
          <div className="req-actions">
            <button className="primary" onClick={run} disabled={running}>{running ? "Reviewing…" : "Run review"}</button>
            <button className="ghost" onClick={() => setEditing((e) => !e)} aria-expanded={editing}>{editing ? "Close editor" : "Edit request"}</button>
          </div>
          {parsed?.clinical?.notes && <blockquote className="req-notes">{result ? highlightSpans(parsed.clinical.notes, evidenceSpans) : parsed.clinical.notes}</blockquote>}
          {editing && (
            <div className="editor">
              <textarea spellCheck={false} value={requestText} aria-label="Request JSON" onChange={(e) => { setRequestText(e.target.value); setActiveCase(""); }} />
              <p className="hint">{parsed ? "Valid JSON. Change any field, then run the review." : "This isn't valid JSON yet."}</p>
            </div>
          )}
        </section>

        {error && <div className="error" role="alert">{error}</div>}

        <ol className="pipeline" aria-label="Agent progress">
          {STEPS.map((s, i) => {
            const st = stepState(s);
            return (
              <li key={s.key} className={`p-${st}`}>
                <span className="p-num">{st === "done" ? "✓" : i + 1}</span>
                <span className="p-label">{s.label}</span>
                <span className="p-sub">
                  {s.key === "evaluate" && ruleCalls.length > 0 && `${ruleCalls.length} rules`}
                  {s.key === "retrieve" && st === "done" && `${(toolCalls.find((t) => t.tool === "graph_retrieve")?.result as string[] | undefined)?.length ?? 0} rules found`}
                  {s.key === "facts" && st === "done" && `${(toolCalls.find((t) => t.tool === "extract_facts_regex")?.result as unknown[] | undefined)?.length ?? 0} facts`}
                  {s.key === "verify" && result && (result.guardrails.passed ? "all passed" : "violation")}
                  {st === "skipped" && "skipped"}
                </span>
              </li>
            );
          })}
          {elapsed !== null && <li className="p-time">{elapsed} ms</li>}
        </ol>

        <section className={`verdict ${result ? "v-" + result.decision : running ? "v-pending" : "v-idle"}`} aria-live="polite">
          <div className="stamp-wrap">
            {result ? (
              <div className="stamp"><span>{VERDICT[result.decision]}</span><small>{result.request_id}</small></div>
            ) : (
              <div className="stamp stamp-empty"><span>{running ? "Reviewing" : "Awaiting review"}</span></div>
            )}
          </div>
          <div className="verdict-body">
            <p className="answer">{answer ? renderAnswer(answer) : running ? "Checking the request against policy…" : "Choose a request on the left, then run the review. The agent checks it against the policy and shows each rule it used."}{running && answer && <span className="caret" />}</p>
            {result && (
              <div className="verdict-meta">
                <span className={result.guardrails.passed ? "ok" : "bad"}>{result.guardrails.passed ? `Grounded: ${result.guardrails.checks.length} guardrail checks passed` : `${result.guardrails.violations.length} guardrail violation(s)`}</span>
                {expected && <span className={expected === result.decision ? "ok" : "bad"}>{expected === result.decision ? "Matches the expected outcome" : `Expected ${VERDICT[expected]}`}</span>}
                <span>{result.citations.length} policy citations</span>
              </div>
            )}
          </div>
        </section>

        <div className="workspace">
          <section className="graph-card" aria-label="Policy subgraph">
            <header>
              <h2>How the policy led to this decision</h2>
              <p>Rules the agent retrieved, coloured by outcome. Select a node to read its policy text.</p>
            </header>
            {result ? <GraphView nodes={result.subgraph.nodes} edges={result.subgraph.edges} highlight={highlight} /> : <div className="empty">{running ? "Building the subgraph…" : "The policy subgraph appears after the review."}</div>}
          </section>

          <section className="evidence" aria-label="Evidence">
            <div className="tabs" role="tablist">
              {([
                ["citations", "Citations", result?.citations.length],
                ["checks", "Checks", result?.rule_checks.filter((c) => c.status !== "NOT_APPLICABLE").length],
                ["insights", "Insights", result?.related_insights.length],
                ["notes", "Notes", result?.extracted_facts.length],
                ["trace", "Trace", toolCalls.length || undefined],
                ["json", "JSON", undefined],
              ] as [Tab, string, number | undefined][]).map(([k, label, n]) => (
                <button key={k} role="tab" aria-selected={tab === k} className={tab === k ? "on" : ""} onClick={() => setTab(k)}>
                  {label}{n !== undefined && <span className="n">{n}</span>}
                </button>
              ))}
            </div>
            <div className="tab-body">
              {!result && tab !== "trace" && <div className="empty">Evidence appears here once the decision is ready.</div>}

              {result && tab === "citations" && (
                <ul className="cites">
                  {result.citations.map((c) => (
                    <li key={c.rule_id} onMouseEnter={() => setHighlight([`rule:${c.rule_id}`])} onMouseLeave={() => setHighlight([])}>
                      <div className="cite-top">
                        <strong>{c.rule_id}</strong>
                        <span>{c.title}</span>
                        {c.status && <span className={`tag t-${c.status}`}>{c.status.replace("_", " ").toLowerCase()}</span>}
                      </div>
                      <q>{c.quote}</q>
                      <small>Policy section {c.section}</small>
                    </li>
                  ))}
                </ul>
              )}

              {result && tab === "checks" && (
                <ul className="checks">
                  {result.rule_checks.filter((c) => c.status !== "NOT_APPLICABLE").map((c) => (
                    <li key={c.rule_id} className={`c-${c.status}`} onMouseEnter={() => setHighlight([`rule:${c.rule_id}`])} onMouseLeave={() => setHighlight([])}>
                      <span className="c-icon" aria-hidden="true">{c.status === "MET" ? "✓" : c.status === "NOT_MET" ? "✕" : "?"}</span>
                      <div>
                        <strong>{c.rule_id} {c.title}</strong>
                        <p>{c.detail}</p>
                      </div>
                    </li>
                  ))}
                </ul>
              )}

              {result && tab === "insights" && (
                <ul className="insights">
                  {result.related_insights.map((ins, i) => (
                    <li key={i} className={`i-${ins.kind}`} onMouseEnter={() => setHighlight(ins.node_ids)} onMouseLeave={() => setHighlight([])}>
                      <span className="i-kind">{{ alternative: "Alternative", next_step: "Next step", appeal: "Your options", related_rule: "Related rule", info: "Possible match" }[ins.kind]}</span>
                      <p>{ins.text}</p>
                    </li>
                  ))}
                  {!result.related_insights.length && <li className="muted">No related insights for this request.</li>}
                </ul>
              )}

              {result && tab === "notes" && (
                <>
                  {parsed?.clinical?.notes && <blockquote className="notes-full">{highlightSpans(parsed.clinical.notes, evidenceSpans)}</blockquote>}
                  <ul className="facts">
                    {result.extracted_facts.map((f, i) => (
                      <li key={i}><strong>{f.field.replaceAll("_", " ")}</strong><span>{Array.isArray(f.value) ? (f.value as string[]).join(", ") : String(f.value)}</span><small>from “{f.evidence_span}”</small></li>
                    ))}
                    {!result.extracted_facts.length && <li className="muted">No facts needed from the notes. The request's structured fields were used.</li>}
                  </ul>
                </>
              )}

              {tab === "trace" && (
                <ol className="trace">
                  {toolCalls.map((t, i) => (
                    <li key={i}>
                      <span className="t-step">{t.step}</span>
                      <code>{t.tool}{t.args && "rule_id" in t.args ? `(${String(t.args.rule_id)})` : ""}</code>
                      {typeof t.result === "string" && <span className={`tag t-${t.result}`}>{t.result.replace("_", " ").toLowerCase()}</span>}
                    </li>
                  ))}
                  {!toolCalls.length && <li className="muted">Tool calls stream here while the agent runs.</li>}
                </ol>
              )}

              {result && tab === "json" && <pre>{JSON.stringify(result, null, 2)}</pre>}
            </div>
          </section>
        </div>
      </main>
    </div>
  );
}
