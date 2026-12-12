import { useMemo, useState, type ReactElement } from "react";
import { Background, Controls, Handle, MarkerType, Position, ReactFlow, type Edge, type Node, type NodeProps } from "@xyflow/react";
import * as dagre from "@dagrejs/dagre";
import type { GEdge, GNode } from "./types";

const W = 200;
const H = 58;

type Data = { g: GNode; highlighted: boolean };

const TYPE_LABEL: Record<string, string> = {
  member: "Member",
  plan: "Plan",
  procedure: "Procedure",
  rule: "Policy rule",
  diagnosis: "Diagnosis",
  document: "Document",
  decision: "Decision",
};

const STATUS_TEXT: Record<string, string> = { MET: "Met", NOT_MET: "Not met", MISSING_INFO: "Missing", NOT_APPLICABLE: "Info", APPROVE: "Approved", DENY: "Denied", REQUEST_INFO: "More info needed" };

function Glyph({ type }: { type: string }) {
  const p: Record<string, ReactElement> = {
    member: <><circle cx="8" cy="5.5" r="2.6" /><path d="M3 14c.6-2.8 2.6-4.3 5-4.3s4.4 1.5 5 4.3" /></>,
    plan: <path d="M8 2l5 2v4c0 3-2.2 5.2-5 6-2.8-.8-5-3-5-6V4z" />,
    procedure: <path d="M8 3v10M3 8h10" />,
    rule: <><path d="M4 2.5h6l2.5 2.5v8.5H4z" /><path d="M6 7h5M6 9.5h5" /></>,
    diagnosis: <path d="M2 8h3l1.5-3.5 3 7L11 8h3" />,
    document: <><path d="M4.5 2.5h7v11h-7z" /><path d="M6.5 5.5h3M6.5 8h3" /></>,
    decision: <path d="M3.5 8.5l3 3 6-7" />,
  };
  return <svg className="glyph" viewBox="0 0 16 16" aria-hidden="true">{p[type]}</svg>;
}

function PolicyNode({ data }: NodeProps<Node<Data>>) {
  const { g, highlighted } = data;
  const related = Boolean(g.data?.neighbor || g.data?.candidate);
  const parts = g.label.split(" ");
  const head = g.type === "rule" ? parts[0] : related ? `Related ${TYPE_LABEL[g.type].toLowerCase()}` : TYPE_LABEL[g.type];
  const body = g.type === "rule" ? parts.slice(1).join(" ") : g.label;
  return (
    <div className={`gn gn-${g.type} gs-${g.status ?? "none"} ${related ? "gn-related" : ""} ${highlighted ? "gn-hl" : ""}`}>
      <Handle type="target" position={Position.Left} />
      {g.type === "decision" ? (
        <div className="gn-decision">{STATUS_TEXT[g.status ?? ""] ?? g.label}</div>
      ) : (
        <>
          <div className="gn-top">
            <Glyph type={g.type} />
            <span>{head}</span>
            {g.status && <i className="gn-dot" title={STATUS_TEXT[g.status]} />}
          </div>
          <div className="gn-label">{body}</div>
        </>
      )}
      <Handle type="source" position={Position.Right} />
    </div>
  );
}

const nodeTypes = { policy: PolicyNode };

function layout(nodes: GNode[], edges: GEdge[]) {
  const g = new dagre.graphlib.Graph();
  g.setGraph({ rankdir: "LR", nodesep: 12, ranksep: 64 });
  g.setDefaultEdgeLabel(() => ({}));
  nodes.forEach((n) => g.setNode(n.id, { width: W, height: n.type === "decision" ? 72 : H }));
  edges.forEach((e) => g.setEdge(e.source, e.target));
  dagre.layout(g);
  return Object.fromEntries(nodes.map((n) => {
    const p = g.node(n.id) as { x: number; y: number };
    return [n.id, { x: p.x - W / 2, y: p.y - (n.type === "decision" ? 36 : H / 2) }];
  }));
}

export default function GraphView({ nodes, edges, highlight }: { nodes: GNode[]; edges: GEdge[]; highlight: string[] }) {
  const [selected, setSelected] = useState<GNode | null>(null);
  const { rfNodes, rfEdges } = useMemo(() => {
    const pos = layout(nodes, edges);
    const hl = new Set(highlight);
    const rfNodes: Node<Data>[] = nodes.map((n) => ({ id: n.id, type: "policy", position: pos[n.id], data: { g: n, highlighted: hl.has(n.id) } }));
    const quiet = new Set(["governed_by", "drives"]);
    const rfEdges: Edge[] = edges.map((e) => {
      const drives = e.label === "drives";
      const dimmed = hl.size > 0 && !hl.has(e.source) && !hl.has(e.target);
      return {
        id: e.id,
        source: e.source,
        target: e.target,
        label: quiet.has(e.label) ? undefined : e.label.replace("_", " "),
        animated: drives,
        markerEnd: { type: MarkerType.ArrowClosed, width: 12, height: 12 },
        className: `${drives ? "e-drives" : ""} ${dimmed ? "e-dim" : ""}`,
        labelStyle: { fontSize: 10, fill: "#5d6a7e" },
        labelBgStyle: { fill: "#ffffff" },
      };
    });
    return { rfNodes, rfEdges };
  }, [nodes, edges, highlight]);

  return (
    <div className="graph">
      <ReactFlow
        key={nodes.map((n) => n.id).join("|")}
        nodes={rfNodes}
        edges={rfEdges}
        nodeTypes={nodeTypes}
        fitView
        fitViewOptions={{ padding: 0.12 }}
        minZoom={0.2}
        nodesConnectable={false}
        proOptions={{ hideAttribution: true }}
        onNodeClick={(_, n) => setSelected((n.data as Data).g)}
        onPaneClick={() => setSelected(null)}
      >
        <Background gap={20} size={1.2} color="#dfe4ec" />
        <Controls showInteractive={false} position="bottom-right" />
      </ReactFlow>
      {selected && (
        <aside className="node-card">
          <div className="nc-head">
            <Glyph type={selected.type} />
            <span>{TYPE_LABEL[selected.type]}</span>
            <button onClick={() => setSelected(null)} aria-label="Close details">×</button>
          </div>
          <strong>{selected.label}</strong>
          {selected.status && <span className={`tag t-${selected.status}`}>{STATUS_TEXT[selected.status]}</span>}
          {typeof selected.data?.text === "string" && <q>{selected.data.text as string}</q>}
          {typeof selected.data?.detail === "string" && <p>{selected.data.detail as string}</p>}
          {typeof selected.data?.section === "string" && <small>Policy section {selected.data.section as string}</small>}
        </aside>
      )}
      <div className="key" aria-label="Legend">
        <span className="k k-met">Met</span>
        <span className="k k-not">Not met</span>
        <span className="k k-miss">Missing</span>
        <span className="k k-rel">Related</span>
      </div>
    </div>
  );
}
