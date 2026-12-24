import {
  Graph,
  layout,
  type GraphLabel,
  type EdgeLabel,
  type NodeLabel,
} from "@dagrejs/dagre";
import { useId, useMemo } from "react";
import type { Row, Schema } from "./client.js";
import { show } from "./records.js";

function build(rows: Row[], node: Schema["Chart"]) {
  const graph = new Graph<GraphLabel, NodeLabel, EdgeLabel>({
    multigraph: true,
  });
  graph.setGraph({
    rankdir: "LR",
    marginx: 15,
    marginy: 15,
    nodesep: 26,
    ranksep: 60,
  });
  const names = new Map<string, string>();
  function register(label: string) {
    const existing = names.get(label);
    if (existing) return existing;
    const id = "v" + names.size;
    names.set(label, id);
    graph.setNode(id, {
      label,
      width: Math.min(240, Math.max(110, label.length * 8 + 30)),
      height: 44,
    });
    return id;
  }
  rows.forEach((row, i) =>
    graph.setEdge(
      register(show(row[node.x])),
      register(show(row[node.y])),
      {},
      "e" + i,
    ),
  );
  layout(graph);
  return graph;
}

export default function GraphView({
  node,
  rows,
}: {
  node: Schema["Chart"];
  rows: Row[];
}) {
  const marker = useId();
  const graph = useMemo(() => build(rows, node), [rows, node]);
  const { width, height } = graph.graph();
  return (
    <div
      className="pysurface-scroll"
      role="region"
      aria-label={node.title + " diagram"}
      tabIndex={0}
    >
      <svg
        className="pysurface-graph"
        role="img"
        aria-label={node.title}
        width={width}
        style={{ minWidth: Math.round((width ?? 0) * 0.72) }}
        height={height}
        viewBox={`0 0 ${width} ${height}`}
      >
        <defs>
          <marker
            id={marker}
            markerWidth="6"
            markerHeight="6"
            refX="6"
            refY="3"
            orient="auto"
          >
            <path d="M0 0 L6 3 L0 6Z" fill="var(--accent)" />
          </marker>
        </defs>
        {graph.edges().map((e) => (
          <polyline
            key={e.name}
            fill="none"
            stroke="var(--accent)"
            strokeWidth="2"
            markerEnd={"url(#" + marker + ")"}
            points={graph
              .edge(e)
              ?.points?.map((p) => p.x + "," + p.y)
              .join(" ")}
          />
        ))}
        {graph.nodes().map((key) => {
          const n = graph.node(key)!;
          const label = n.label ?? "";
          return (
            <g key={key} transform={`translate(${n.x},${n.y})`}>
              <title>{label}</title>
              <rect
                x={-n.width / 2}
                y={-22}
                width={n.width}
                height={44}
                rx={node.variant === "agent-graph" ? 22 : 7}
                fill="var(--hover)"
                stroke="var(--accent)"
              />
              <text textAnchor="middle" y={4}>
                {label.length > 28 ? label.slice(0, 27) + "…" : label}
              </text>
            </g>
          );
        })}
      </svg>
    </div>
  );
}
